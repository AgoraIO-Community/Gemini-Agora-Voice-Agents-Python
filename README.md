# Agora Conversational AI Python Quickstart

## Gemini cascade on the v3 API

This recipe uses the published Agora Agents SDK for Python **3.0.0b1**
(`agora-agents==3.0.0b1`, pinned exactly because it is a pre-release). It starts
ephemeral v3 sessions at `https://agents.api.agora.io`; the region is optional and
defaults to global. The pipeline is GeminiSTT `gemini-3.5-transcribe-live` →
Gemini `gemini-3.6-flash` → Gemini 3.8 Flash TTS, all generally available on v3
with bring-your-own-key. All three stages use server-only `GOOGLE_API_KEY`, sent as
a BYOK credential. No `agora-feature` header or preview endpoint is involved. The v2
version of this recipe lives on the [`v2` branch](../../tree/v2).

Set these optional values in `server/.env.local`:

```dotenv
GEMINI_TTS_MODEL=gemini-3.8-flash-tts
GEMINI_TTS_VOICE=Puck
GEMINI_TTS_STYLE="warm and reassuring"
```

Use `GEMINI_TTS_MODEL=gemini-3.8-flash-tts` and restart the backend after configuration changes.
SDK dependencies are pinned to 3.0.0b1; no sibling SDK checkout is required.

Build and run a real-time voice agent with **GeminiSTT**, Gemini 3.6, and Gemini TTS.

This project includes a Next.js web client and a Python FastAPI backend. The browser connects to Agora RTC and RTM, while the backend creates and manages the Conversational AI agent session.

## Pipeline

```text
Microphone -> GeminiSTT -> Gemini 3.6 LLM -> Gemini TTS -> Browser
```

Gemini ASR, Gemini LLM, and Gemini TTS use the same server-only Google API key.

## Prerequisites

- Python 3.10 or newer
- [Bun](https://bun.sh/)
- [Agora CLI](https://github.com/AgoraIO/cli)
- An Agora project with Conversational AI access enabled
- A Google API key with access to Gemini

## Quickstart

### 1. Clone the repository

```bash
git clone https://github.com/AgoraIO-Community/Gemini-Agora-Voice-Agents-Python.git
cd Gemini-Agora-Voice-Agents-Python
```

### 2. Install and sign in to the Agora CLI

Skip installation if `agora` is already available on your path.

```bash
curl -fsSL https://raw.githubusercontent.com/AgoraIO/cli/main/install.sh | sh -s -- --add-to-path
agora login
agora project use <project-id-or-name>
```

### 3. Create the local environment

Install dependencies and create `server/.env.local` from the example:

```bash
bun run setup
```

Write the Agora App ID and App Certificate from the selected Agora project:

```bash
agora project env write server/.env.local
```

Open `server/.env.local` and add your Google API key:

```env
GOOGLE_API_KEY=your_google_api_key
```

Keep `server/.env.local` private. It is ignored by Git and is never sent to the browser.

### 4. Run the application

```bash
bun run doctor:local
bun run dev
```

Open [http://localhost:3000](http://localhost:3000) and select **Start conversation**.

| Service | URL |
| --- | --- |
| Web client | [http://localhost:3000](http://localhost:3000) |
| FastAPI backend | [http://localhost:8000](http://localhost:8000) |
| FastAPI docs | [http://localhost:8000/docs](http://localhost:8000/docs) |

## Configuration

The backend reads configuration from `server/.env.local`.

| Variable | Required | Description |
| --- | :---: | --- |
| `AGORA_APP_ID` | Yes | Agora project App ID. |
| `AGORA_APP_CERTIFICATE` | Yes | Server-only certificate used to create RTC and RTM tokens. |
| `GOOGLE_API_KEY` | Yes | Google API key used by GeminiSTT, Gemini 3.6, and Gemini TTS. |
| `AGENT_GREETING` | No | Overrides the default opening message. |
| `GEMINI_TTS_MODEL` | No | TTS model; defaults to `gemini-3.8-flash-tts`. |
| `GEMINI_TTS_VOICE` | No | Default Gemini TTS voice; defaults to `Puck`. |
| `GEMINI_TTS_STYLE` | No | Optional description of the speaking style. |
| `PORT` | No | FastAPI port. Defaults to `8000`. |

The source template is [`server/.env.example`](server/.env.example).

## Voice selection and cues

Choose from all 30 Gemini voices before starting; Puck is the default. The selected
voice applies to that session. API callers that omit `ttsVoice` use
`GEMINI_TTS_VOICE` or Puck. End the conversation to choose another voice.

The prompt describes the Gemini ASR/LLM/TTS pipeline and selected voice and model.
It permits occasional performance cues. The transcript view hides known cues in
agent messages, including incomplete streamed cues; raw transcript events and TTS
input stay unchanged. The **Show cues** toggle displays cues in the transcript.
Cues are written in square brackets, such as `[laugh]` and `[short pause]`; the v3 API does not accept angle-bracket tags in instructions. Streaming cue interpretation by the TTS has not been verified.

The agent introduces itself as **Gemini** in the prompt and default greeting.

## How it works

1. The browser requests a channel, UID, and RTC/RTM token from FastAPI.
2. The browser joins Agora RTC and RTM and publishes microphone audio.
3. FastAPI starts an ephemeral v3 agent session in the channel.
4. GeminiSTT transcribes the user, Gemini 3.6 generates the response, and Gemini TTS produces the agent audio.
5. Transcript and agent state are delivered to the browser over RTM. v3 sessions do not deliver agent metrics or error events, so the pipeline latency panel stays empty.

The browser uses stable `/api/*` paths. In local development, Next.js rewrites those requests to FastAPI through `AGENT_BACKEND_URL`.

## Commands

```bash
bun run setup          # Install dependencies and create server/.env.local
bun run doctor:local  # Check local prerequisites and environment
bun run dev            # Run FastAPI and Next.js together
bun run verify         # Run the verification suite
```

## Troubleshooting

### The agent does not join

Run `bun run doctor:local` and confirm that `AGORA_APP_ID`, `AGORA_APP_CERTIFICATE`, and `GOOGLE_API_KEY` are non-empty. Also confirm that the selected Agora project has Conversational AI access enabled.

### The browser cannot reach the backend

Confirm that FastAPI is listening on port `8000`. When running the web client separately, set:

```bash
cd web
AGENT_BACKEND_URL=http://localhost:8000 bun run dev
```

### No transcript or audio appears

Check the browser console for the agent connection and confirm that microphone permission was granted. The pipeline panel displays the latest Gemini ASR, Gemini LLM, and Gemini TTS latency metrics when those events arrive.

## Project structure

```text
web/                    Next.js voice conversation UI
server/                 Python FastAPI and Agora Agent Server SDK integration
server/.env.example     Safe configuration template
ARCHITECTURE.md         Runtime architecture and request flow
docs/ai/RECIPE.md       Implementation recipe and design constraints
```

## Documentation

- [Architecture](ARCHITECTURE.md)
- [Implementation recipe](docs/ai/RECIPE.md)
- [Server README](server/README.md)

## License

Released under the [MIT License](LICENSE).
