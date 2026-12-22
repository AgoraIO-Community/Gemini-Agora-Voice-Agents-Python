# Managed Agent Config

> **When to Read This:** Load this document when you are changing the agent's prompt, voice, VAD behavior, model selection, session options, or wiring a bring-your-own-key (BYOK) provider on the Python side.

## Where It Lives

All managed agent configuration is in `server/src/agent.py`. The browser sends `{ channelName, rtcUid, userUid }` to `POST /startAgent`, which the FastAPI handler forwards to `agent.start(...)`. That method builds an SDK-driven agent and creates an async session.

## The Agent Builder Chain

The v3 `AsyncAgora` client is constructed once, with no area: the SDK defaults to the global host `https://agents.api.agora.io`. All three provider stages reuse `GOOGLE_API_KEY` as a BYOK credential; Gemini STT, LLM and TTS are Google-backed rather than Agora-managed. They are GA on v3, so no `agora-feature` header is sent.

```python
from agora_agent import AsyncAgora
from agora_agent.agentkit import Agent as AgoraAgent
from agora_agent.agentkit.vendors import Gemini, GeminiSTT, GeminiTTS

self.client = AsyncAgora(
    app_id=self.app_id,
    app_certificate=self.app_certificate,
)

agora_agent = AgoraAgent(
    client=self.client,
    instructions=instructions,  # AGENT_PROMPT + current model and voice
    greeting=self.greeting,
    turn_detection={
        "language": "en-US",
        "speech_threshold": 0.5,
        "start_of_speech": {"type": "vad", "interrupt_duration_ms": 160, "prefix_padding_ms": 300},
        "end_of_speech": {"type": "vad", "silence_duration_ms": 480},
    },
).with_stt(GeminiSTT(
    api_key=self.google_api_key,
    model="gemini-3.5-transcribe-live",
    language_hints=["en-US"],
    custom_vocabulary=["Agora", "Gemini"],
    word_timestamp=False,
)).with_llm(Gemini(
    api_key=self.google_api_key,
    model="gemini-3.6-flash",
    failure_message="Please wait a moment.",
    max_history=15,
)).with_tts(GeminiTTS(
    api_key=self.google_api_key,
    model="gemini-3.8-flash-tts",
    voice="Puck",
    style="warm and reassuring",
))
```

## Editing Each Surface

### Change the prompt

Edit the `AGENT_PROMPT` string constant at the top of `agent.py`. Keep it concise — long prompts amplify LLM latency. Do not use angle-bracket tags such as `<laugh>`; write performance cues in square brackets.

### Change the greeting

Set `AGENT_GREETING` in `server/.env.local`, or change the inline fallback string in `Agent.__init__`.

### Change VAD

Edit the `turn_detection` dict on `AgoraAgent`. v3 uses a flat shape: `speech_threshold`, `start_of_speech`, and `end_of_speech` sit directly in the dict, and each boundary sets `"type": "vad"`. Do not use the v2 `"config"` wrapper, `"mode"`, or `"vad_config"` keys. Tuning notes:

- `speech_threshold` — VAD activation sensitivity (0.0–1.0). Lower values trigger on quieter audio.
- `interrupt_duration_ms` — minimum user speech before the agent yields. Lower = more responsive interruptions.
- `prefix_padding_ms` — audio captured before VAD triggers; raise if early phonemes are clipped.
- `silence_duration_ms` — silence after speech before VAD ends the turn. Raise for slow speakers.

### Swap STT / LLM / TTS

The defaults are `GeminiSTT` (`gemini-3.5-transcribe-live`), Gemini `gemini-3.6-flash`, and GeminiTTS (`gemini-3.8-flash-tts`, voice `Puck`). They all reuse `GOOGLE_API_KEY`. Replace the corresponding constructor only for an intentional provider change, and document any new credential in `server/.env.example`.

Gemini custom vocabulary and word timestamps are incompatible. Keep `word_timestamp=False` explicit whenever `custom_vocabulary` is configured; the SDK rejects `word_timestamp=True` with a custom vocabulary.

### Session-Level Tuning

- `idle_timeout` (seconds) — drop to 15 for short demos.
- `max_duration` (seconds) — keep aligned with `token_expire` in `get_config`; the SDK sends `lifecycle.max_duration_ms`.
- `audio_scenario` — `"chorus"` for the web client, sent as `transport.audio_scenario`.
- `agent_uid` — the UID the agent occupies in the channel; must match the value the browser expects.

v3 has no `data_channel`, `enable_rtm`, `enable_metrics`, or `enable_error_message` switches. RTM is always on; agent metrics and error events are not delivered.

## Async Lifetime

`Agent` is constructed once, lazily on the first `/startAgent` (`_get_agent()` in `server.py`). Every request reuses the same instance. `Agent.start` returns the new session metadata; `Agent.stop(agent_id)` ends the corresponding session.

Do not hold per-request state on `Agent`. If you need correlation, use the returned `agent_id` and pass it through subsequent calls.

## Response Contract

`startAgent` returns:

```json
{
  "code": 0,
  "msg": "success",
  "data": {
    "agent_id": "string",
    "channel_name": "string",
    "status": "started"
  }
}
```

The client stores `agent_id` in `agoraData` and later passes it to `/api/stopAgent`.

Stop calls the retained session, or `client.stop_agent(agent_id)` when this worker has none. 404 and 409 `TaskNotRunning` / `TaskConflict` count as already stopped; a failed stop is raised and the session is kept for a retry.

## Verification

`bun run verify:backend` runs `py_compile` so syntax errors surface, but it does not exercise behavior. `bun run verify:local:fastapi` runs the FastAPI app with `FakeAgent` patched in to ensure routes match expected shapes without touching the real Agora cloud.

After editing `agent.py`, run:

```bash
bun run verify:backend
bun run verify:local:fastapi
bun run verify:web:api
```

## Failure Modes

| Symptom                                                | Cause                                                                  |
| ------------------------------------------------------ | ---------------------------------------------------------------------- |
| Routes return `500 Service not properly configured`    | Missing `AGORA_APP_ID`, `AGORA_APP_CERTIFICATE`, or `GOOGLE_API_KEY`; `Agent()` raises `ValueError` at import and `agent` stays `None`. |
| `400` from `/startAgent` on a valid request            | `Agent.start` raised `ValueError` — usually missing UID fields.         |
| Agent joins but never speaks                           | `GOOGLE_API_KEY` missing/invalid or GeminiTTS voice settings changed incorrectly. |
| Agent state stuck in `IDLE`                            | RTM not subscribed yet.                                                  |
| Transcript fragments arrive but no metrics             | Expected: v3 sessions do not deliver agent metrics.                      |
| Assistant only says "Please wait a moment."            | The Gemini LLM call failed, for example a Google key without credits.    |
| Import error on `from agora_agent.agentkit import ...` | SDK version mismatch; `pip install -r server/requirements.txt`.          |

## See Also

- [Back to Architecture](../02_architecture.md)
- [Back to Workflows](../05_workflows.md)
- [Session Lifecycle](session_lifecycle.md)
