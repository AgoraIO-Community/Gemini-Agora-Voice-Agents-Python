# 02 Architecture

> Split frontend + backend in one repo: Next.js browser app proxies `/api/*` to a Python FastAPI service that drives the Agora Conversational AI managed agent.

## High-Level Topology

```
   Browser tab                       Next.js (web/)               Python (server/)
   ┌────────────────────┐    fetch  ┌──────────────────────┐ HTTP ┌───────────────────────┐
   │ LandingPage.tsx    │──────────▶│ /api/get_config      │─────▶│ GET  /get_config      │
   │ ConversationCmp.tsx│           │ /api/startAgent      │─────▶│ POST /startAgent      │
   │ AgoraVoiceAI       │◀──────────│ /api/stopAgent       │─────▶│ POST /stopAgent       │
   │ agora-rtc-react    │  JSON     │ next.config.ts       │      │ FastAPI + CORS        │
   │ agora-rtm          │           │  rewrites()          │      │ AsyncAgora + AgoraAgent│
   └─────┬──────┬───────┘           └──────────────────────┘      └──────────┬────────────┘
         │      │ RTM data                                                   │ HTTPS
         │ RTC  │                                                            ▼
         ▼      ▼                                                Agora Conversational AI
   Agora media + RTM cloud                          (GeminiSTT → Gemini → GeminiTTS session)
```

## Voice Session Lifecycle

1. `LandingPage` calls `getConfig()` → `GET /api/get_config` → FastAPI returns `data: { app_id, token, uid, channel_name, agent_uid }`.
2. In parallel:
   - `startAgent(channel_name, Number(agent_uid), Number(uid))` → `POST /api/startAgent` → FastAPI starts the managed agent.
   - `new AgoraRTM.RTM(appId, uid).login({ token })` → `subscribe(channel_name)`.
3. `ConversationComponent` mounts inside a dynamic `AgoraRTCProvider` (RTC client in `useRef` for StrictMode safety) and:
   - `useJoin` joins RTC.
   - `useLocalMicrophoneTrack` + `usePublish` start mic publishing.
   - `AgoraVoiceAI.init({ rtcEngine, rtmConfig: { rtmEngine: rtmClient } })` wires transcripts, state, metrics.
   - `subscribeMessage(channel_name)` opens the toolkit's RTM channel.
4. End: `stopAgent(agentId)` → `POST /api/stopAgent` → FastAPI stops the agent. `rtmClient.logout()` follows.
5. Renewal: on RTC `token-privilege-will-expire`, the client fetches `getConfig()` twice (once for RTC uid, once for the stored `agoraData.uid`) and renews RTC + RTM separately.

## How `/api/*` Reaches FastAPI

`web/next.config.ts`:

```ts
async rewrites() {
  const backendUrl = process.env.AGENT_BACKEND_URL?.replace(/\/$/, '');
  if (!backendUrl) return [];
  return [
    { source: '/api/get_config',  destination: `${backendUrl}/get_config` },
    { source: '/api/startAgent',  destination: `${backendUrl}/startAgent` },
    { source: '/api/stopAgent',   destination: `${backendUrl}/stopAgent` },
  ];
}
```

If `AGENT_BACKEND_URL` is unset/empty, **no rewrites register** — the client cannot reach the backend. `bun run dev` always exports `AGENT_BACKEND_URL=http://localhost:8000` before starting Next.

## FastAPI Shape

`server/src/server.py`:

- `FastAPI(title="...", version="2.0.0")`.
- `CORSMiddleware` with `allow_origins=["*"]`, `allow_credentials=True`.
- Reads `server/.env.local` then `server/.env` via `python-dotenv` at startup, resolved relative to `server/src/server.py`.
- Constructs the `Agent` lazily on the first `/startAgent` (`_get_agent()`), so `/get_config` works without `GOOGLE_API_KEY`.
- Routes registered on an `APIRouter`: `GET /get_config`, `POST /startAgent`, `POST /stopAgent`.
- All responses use the envelope `{ "code": 0, "msg": "success", "data": ... }`.
- Errors funnel through `_to_http_error` → `HTTPException` (`ValueError → 400`, `RuntimeError → 500`, else `500`).
- `uvicorn.run(app, host="0.0.0.0", port=PORT)` under `if __name__ == "__main__":`.

`server/src/agent.py`:

- `get_config` treats missing, zero, and negative UIDs as "generate a usable UID" before minting an RTC+RTM token.
- `Agent.start(channel_name, rtc_uid, user_uid, tts_voice)` uses the v3 `AsyncAgora` client (global host `https://agents.api.agora.io`), builds `AgoraAgent` from `agora-agents` (`agora_agent`), and starts an ephemeral v3 session whose ID is returned as `agent_id`.
- `Agent.stop(agent_id)` stops the retained session, or calls `client.stop_agent(agent_id)` when there is none; already-stopped sessions count as success.

## Managed Agent Defaults (server/src/agent.py)

| Stage | Vendor       | Config highlights                                                          |
| ----- | ------------ | -------------------------------------------------------------------------- |
| STT   | `GeminiSTT` | `gemini-3.5-transcribe-live`, `language_hints=["en-US"]`, custom vocabulary |
| LLM   | `Gemini`    | `model="gemini-3.6-flash"`, `failure_message`, `max_history=15`             |
| TTS | `GeminiTTS` | `gemini-3.8-flash-tts`, voice `Puck`, natural-language `style` |
| VAD   | Agora        | Flat v3 `turn_detection` dict: `start_of_speech` / `end_of_speech` with `type: "vad"` |

Session options: `idle_timeout=30`, `max_duration=3600`, `audio_scenario="chorus"`. There are no RTM, data-channel, metrics, or error-message switches: v3 rejects them. RTM is the only data channel and is always on; agent metrics and error events are not delivered.

## Why This Shape

- Python backend gives Python developers a familiar host for Conversational AI integration.
- Next.js rewrites hide backend placement from the browser — `/api/*` is the only URL the client knows.
- Single repo keeps web and backend changes reviewable together while preserving deploy separation.

## Related Deep Dives

- [Managed Agent Config](L2/managed_agent_config.md) — Full `agent.py` chain and tunable fields.
- [Session Lifecycle](L2/session_lifecycle.md) — Detailed client orchestration including renewal.
- [Verification Scripts](L2/verification_scripts.md) — How the contract harness asserts the proxy boundary.


### Voice selection

Choose a voice before starting a conversation. The selector lists all 30 Gemini
voice names and defaults to Puck. The selected voice is sent as optional
`ttsVoice` in the start request and applies to that session only. API callers
that omit it retain the `GEMINI_TTS_VOICE` environment default (or Puck).
End the conversation to choose another voice.

The prompt describes the Gemini ASR/LLM/TTS pipeline and the session's selected
voice and model. It permits occasional performance cues. The transcript view
hides only known cues in agent messages (including incomplete streaming cues);
raw toolkit events and TTS input remain unchanged. Streaming cue interpretation
by the TTS has not been verified.

The transcript header includes a **Show cues** toggle, off by default. It changes
only rendered agent text and never modifies TTS input or raw transcript events.

The agent introduces itself as **Gemini** in the prompt and default greeting.
