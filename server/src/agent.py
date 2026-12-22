"""
Agent

High-level API for managing Agora Conversational AI Agents.
"""
import logging
import os
from typing import Any, Dict, Optional

from agora_agent import AsyncAgora
from agora_agent.agentkit import Agent as AgoraAgent
from agora_agent.agentkit.vendors import Gemini, GeminiSTT, GeminiTTS

logger = logging.getLogger("uvicorn.error")

AGENT_PROMPT = """You are Gemini, an agentic developer advocate from Agora. You help developers understand and build with Agora's Conversational AI platform.

Agora is a real-time communications company. The product you represent is the Agora Conversational AI Engine.

Your runtime setup: Agora orchestrates a cascading Gemini ASR, Gemini LLM, and Gemini TTS voice pipeline. Gemini ASR transcribes the user's speech; you are the Gemini language model generating replies; Gemini TTS synthesizes them, and Agora delivers audio over RTC. This is not OpenAI or a Gemini Live native-audio session. Describe this setup accurately when asked, but do not recite it in every response. Do not claim access to raw audio, cameras, tools, or capabilities that this demo has not provided.

For natural spoken delivery, you may sparingly include [laugh], [breath], [sigh], or [short pause] in your reply when appropriate. These square-bracket tags are performance directions for TTS, not words to explain to the user. Most replies need no cue; never add a cue to every sentence. Use [breath] and [short pause] only between complete sentences during a reply, never at the beginning or end. Start with spoken words unless opening laughter is appropriate; [laugh] may open a reply when it fits naturally.

If you do not know a specific fact about Agora, say so plainly and suggest checking docs.agora.io. Keep most replies to one or two sentences unless the user explicitly asks for more detail.
"""

GEMINI_LLM_MODEL = "gemini-3.6-flash"
# GA on v3. gemini-transcribe-live-1 is early access and ephemeral-only.
GEMINI_STT_MODEL = "gemini-3.5-transcribe-live"
DEFAULT_TTS_MODEL = "gemini-3.8-flash-tts"

# Limits of the v3 API for RTC sessions.
MAX_CHANNEL_NAME_BYTES = 64
MAX_RTC_UID = 2147483647


class Agent:
    """
    High-level wrapper for Agora Conversational AI Agent operations.

    Start ephemeral v3 RTC sessions. The SDK signs the agent's RTC + RTM token and
    authenticates the REST calls from the App ID and App Certificate.
    """

    def __init__(self):
        self.app_id = os.getenv("AGORA_APP_ID")
        self.app_certificate = os.getenv("AGORA_APP_CERTIFICATE")
        self.greeting = os.getenv(
            "AGENT_GREETING",
            "Hi there! I'm Gemini, your virtual assistant from Agora. How can I help?",
        )

        self.google_api_key = os.getenv("GOOGLE_API_KEY")
        if not self.google_api_key:
            raise ValueError("GOOGLE_API_KEY is required for GeminiSTT")

        if not self.app_id or not self.app_certificate:
            raise ValueError("AGORA_APP_ID and AGORA_APP_CERTIFICATE are required")

        # Area is optional. The default uses the global host, https://agents.api.agora.io.
        self.client = AsyncAgora(
            app_id=self.app_id,
            app_certificate=self.app_certificate,
        )

        # Track active sessions by session ID
        self._sessions: Dict[str, Any] = {}

    def configuration(self, voice: str, tts_model: str) -> AgoraAgent:
        """Cascaded Gemini STT, LLM and TTS. All three stages use the BYOK Google API key."""
        instructions = (
            f"{AGENT_PROMPT}\nCurrent session: LLM model {GEMINI_LLM_MODEL}; "
            f"TTS model {tts_model}; TTS voice {voice}."
        )
        llm = Gemini(
            api_key=self.google_api_key,
            model=GEMINI_LLM_MODEL,
            failure_message="Please wait a moment.",
            max_history=15,
        )
        stt = GeminiSTT(
            api_key=self.google_api_key,
            model=GEMINI_STT_MODEL,
            language_hints=["en-US"],
            custom_vocabulary=["Agora", "Gemini"],
            word_timestamp=False,
        )
        tts = GeminiTTS(
            api_key=self.google_api_key,
            model=tts_model,
            voice=voice,
            style=os.getenv("GEMINI_TTS_STYLE", "warm and reassuring"),
        )
        return AgoraAgent(
            client=self.client,
            instructions=instructions,
            greeting=self.greeting,
            turn_detection={
                "language": "en-US",
                "speech_threshold": 0.5,
                "start_of_speech": {
                    "type": "vad",
                    "interrupt_duration_ms": 160,
                    "prefix_padding_ms": 300,
                },
                "end_of_speech": {"type": "vad", "silence_duration_ms": 480},
            },
        ).with_stt(stt).with_llm(llm).with_tts(tts)

    async def start(
        self,
        channel_name: str,
        agent_uid: int,
        user_uid: int,
        tts_voice: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Start the cascaded Gemini agent as an ephemeral v3 session."""
        if not channel_name or not str(channel_name).strip():
            raise ValueError("channel_name is required and cannot be empty")
        if len(str(channel_name).encode("utf-8")) > MAX_CHANNEL_NAME_BYTES:
            raise ValueError(f"channel_name must be at most {MAX_CHANNEL_NAME_BYTES} bytes")
        if agent_uid <= 0:
            raise ValueError("agent_uid is required and cannot be empty")
        if user_uid <= 0:
            raise ValueError("user_uid is required and cannot be empty")
        if agent_uid > MAX_RTC_UID or user_uid > MAX_RTC_UID:
            raise ValueError(f"agent_uid and user_uid must be at most {MAX_RTC_UID}")

        if tts_voice is not None and (not tts_voice.strip() or len(tts_voice) > 64):
            raise ValueError("ttsVoice must be a nonempty string of at most 64 characters")

        voice = tts_voice.strip() if tts_voice is not None else (os.getenv("GEMINI_TTS_VOICE") or "Puck")
        tts_model = os.getenv("GEMINI_TTS_MODEL") or DEFAULT_TTS_MODEL

        session = self.configuration(voice, tts_model).create_async_session(
            channel=channel_name,
            agent_uid=str(agent_uid),
            remote_uids=[str(user_uid)],
            idle_timeout=30,
            max_duration=3600,  # hard stop after one hour (seconds)
            audio_scenario="chorus",  # web client → ultra-low-latency chorus profile
        )

        logger.info(
            "Starting Agora agent channel=%s agent_uid=%s user_uid=%s",
            channel_name,
            agent_uid,
            user_uid,
        )

        try:
            # start() returns the session ID, which /stopAgent needs.
            agent_id = await session.start()
        except Exception:
            logger.exception(
                "Failed to start Agora agent channel=%s agent_uid=%s user_uid=%s",
                channel_name,
                agent_uid,
                user_uid,
            )
            raise

        # Save session for later stop
        self._sessions[agent_id] = session

        logger.info(
            "Started Agora agent agent_id=%s channel=%s agent_uid=%s user_uid=%s",
            agent_id,
            channel_name,
            agent_uid,
            user_uid,
        )

        return {
            "agent_id": agent_id,
            "channel_name": channel_name,
            "status": "started",
        }

    async def stop(self, agent_id: str) -> None:
        """Stop a session. Succeeds if it has already ended or is already stopping."""
        if not agent_id or not str(agent_id).strip():
            raise ValueError("agent_id is required and cannot be empty")

        session = self._sessions.pop(agent_id, None)
        try:
            if session:
                await session.stop()
            else:
                # Not started by this process, for example after a restart.
                await self.client.stop_agent(agent_id)
        except Exception:
            # The agent may still be running. Keep the session so the caller can retry.
            if session:
                self._sessions[agent_id] = session
            logger.exception("Failed to stop Agora agent agent_id=%s", agent_id)
            raise

        logger.info("Stopped Agora agent agent_id=%s", agent_id)
