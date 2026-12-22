"""Agent environment validation and all-Google wiring (SDK session monkeypatched)."""
import asyncio
import sys

import pytest


def _fresh_agent_module():
    sys.modules.pop("agent", None)
    import agent

    return agent


@pytest.mark.parametrize("missing", ["AGORA_APP_ID", "AGORA_APP_CERTIFICATE"])
def test_agent_requires_env(fake_env, monkeypatch, missing):
    monkeypatch.delenv(missing, raising=False)
    agent = _fresh_agent_module()
    with pytest.raises(ValueError):
        agent.Agent()


def test_agent_constructs_with_full_env(fake_env):
    agent = _fresh_agent_module()
    instance = agent.Agent()
    assert instance.app_id == "0123456789abcdef0123456789abcdef"
    assert instance.client is not None


@pytest.mark.parametrize("voice", [None, "Kore", "Zephyr"])
def test_start_ephemeral_rtc_session_with_google_byok(fake_env, monkeypatch, voice):
    import json
    import httpx

    monkeypatch.delenv("GEMINI_TTS_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_TTS_VOICE", raising=False)
    monkeypatch.delenv("GEMINI_TTS_STYLE", raising=False)
    agent = _fresh_agent_module()
    requests = []

    async def send(self, request, **kwargs):
        requests.append((request.method, str(request.url), json.loads(request.content or "{}")))
        return httpx.Response(200, json={
            "agent_session_id": "session-id", "create_ts": 1, "status": "running"
        }, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    result = asyncio.run(agent.Agent().start("ch", 111, 222, tts_voice=voice))
    assert result == {"agent_id": "session-id", "channel_name": "ch", "status": "started"}
    (method, url, body), = requests
    assert (method, url) == (
        "POST",
        f"https://agents.api.agora.io/v1/projects/{fake_env['AGORA_APP_ID']}/sessions/ephemeral",
    )
    config = body["agent"]
    assert {"advanced_features", "parameters"}.isdisjoint(config)
    assert config["greeting"]["text"].startswith("Hi there! I'm Gemini")
    # v3 rejects angle-bracket tags in instructions; cues use square brackets.
    assert "<" not in config["instructions"] and ">" not in config["instructions"]
    assert f"TTS voice {voice or 'Puck'}" in config["instructions"]
    pipeline = config["pipeline"]
    assert "mllm" not in pipeline
    byok = {"mode": "byok", "fields": {"api_key": "google-api-key"}}
    asr = pipeline["asr"]
    assert asr["vendor"] == "gemini" and asr["model"] == "gemini-3.5-transcribe-live"
    assert asr["credential"] == byok
    assert asr["params"]["language_hints"] == ["en-US"]
    assert asr["params"]["custom_vocabulary"] == ["Agora", "Gemini"]
    assert asr["params"]["word_timestamp"] is False
    llm = pipeline["llm"]
    assert llm["vendor"] == "gemini" and llm["model"] == "gemini-3.6-flash"
    assert llm["credential"] == byok
    assert llm["max_history"] == 15 and llm["failure_message"] == "Please wait a moment."
    tts = pipeline["tts"]
    assert tts["vendor"] == "gemini" and tts["credential"] == byok
    assert tts["params"]["model"] == "gemini-3.8-flash-tts"
    assert tts["params"]["voice"] == (voice or "Puck")
    assert tts["params"]["style"] == "warm and reassuring"
    detection = pipeline["turn_detection"]
    assert detection["start_of_speech"]["type"] == "vad"
    assert detection["end_of_speech"] == {"type": "vad", "silence_duration_ms": 480}
    transport = body["transport"]
    assert transport["type"] == "rtc" and transport["channel"] == "ch"
    assert transport["uid"] == "111" and transport["subscribe_uids"] == ["222"]
    assert transport["audio_scenario"] == "chorus" and transport["token"]
    assert body["lifecycle"] == {"idle_timeout_ms": 30000, "max_duration_ms": 3600000}


def test_start_validates_arguments(fake_env, monkeypatch):
    agent = _fresh_agent_module()
    from agora_agent.agentkit import Agent as AgoraAgent

    monkeypatch.setattr(AgoraAgent, "create_async_session", lambda self, **k: None)
    instance = agent.Agent()
    with pytest.raises(ValueError):
        asyncio.run(instance.start(channel_name="", agent_uid=1, user_uid=2))
    with pytest.raises(ValueError):
        asyncio.run(instance.start(channel_name="c", agent_uid=0, user_uid=2))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"channel_name": "c" * 65, "agent_uid": 1, "user_uid": 2},
        {"channel_name": "\u00e9" * 33, "agent_uid": 1, "user_uid": 2},  # 66 UTF-8 bytes
        {"channel_name": "c", "agent_uid": 2147483648, "user_uid": 2},
        {"channel_name": "c", "agent_uid": 1, "user_uid": 2147483648},
    ],
)
def test_start_rejects_values_beyond_rtc_limits(fake_env, monkeypatch, kwargs):
    agent = _fresh_agent_module()
    from agora_agent.agentkit import Agent as AgoraAgent

    created = []
    monkeypatch.setattr(AgoraAgent, "create_async_session", lambda self, **k: created.append(k))
    with pytest.raises(ValueError):
        asyncio.run(agent.Agent().start(**kwargs))
    assert created == []


def test_start_accepts_rtc_limits(fake_env, monkeypatch):
    agent = _fresh_agent_module()
    from agora_agent.agentkit import Agent as AgoraAgent

    class FakeSession:
        async def start(self):
            return "session-max"

    monkeypatch.setattr(AgoraAgent, "create_async_session", lambda self, **k: FakeSession())
    result = asyncio.run(
        agent.Agent().start(channel_name="c" * 64, agent_uid=2147483647, user_uid=2147483647)
    )
    assert result["agent_id"] == "session-max"


def _mock_api(monkeypatch, stop_response):
    """Answer the SDK's HTTP requests; ``stop_response`` is (status_code, body) and can be replaced."""
    import httpx

    api = {"requests": [], "stop": stop_response}

    async def send(self, request, **kwargs):
        api["requests"].append(f"{request.method} {request.url}")
        if request.url.path.endswith(":stop"):
            status_code, body = api["stop"]
        else:
            status_code, body = 201, {"agent_session_id": "session-id", "create_ts": 1, "status": "starting"}
        return httpx.Response(status_code, json=body, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    return api


STOP_URL = "POST https://agents.api.agora.io/v1/projects/0123456789abcdef0123456789abcdef/sessions/{}:stop"
STOPPING = (200, {"agent_session_id": "session-id", "status": "stopping"})


def test_stop_uses_session_or_agent_id(fake_env, monkeypatch):
    api = _mock_api(monkeypatch, STOPPING)
    instance = _fresh_agent_module().Agent()

    asyncio.run(instance.start("ch", 111, 222))
    asyncio.run(instance.stop("session-id"))
    assert api["requests"][1:] == [STOP_URL.format("session-id")]

    asyncio.run(instance.stop("unknown-id"))
    assert api["requests"][2:] == [STOP_URL.format("unknown-id")]


@pytest.mark.parametrize("active", [True, False])
@pytest.mark.parametrize(
    "status_code, reason",
    [(404, "TaskNotFound"), (409, "TaskNotRunning"), (409, "TaskConflict")],
)
def test_stop_treats_finished_session_as_success(fake_env, monkeypatch, status_code, reason, active):
    api = _mock_api(monkeypatch, (status_code, {"reason": reason}))
    instance = _fresh_agent_module().Agent()
    if active:
        asyncio.run(instance.start("ch", 111, 222))
    asyncio.run(instance.stop("session-id"))
    assert api["requests"][-1] == STOP_URL.format("session-id")


@pytest.mark.parametrize("active", [True, False])
def test_failed_stop_is_raised_and_can_be_retried(fake_env, monkeypatch, active):
    from agora_agent.core.api_error import ApiError

    api = _mock_api(monkeypatch, (500, {"reason": "InternalError"}))
    instance = _fresh_agent_module().Agent()
    if active:
        asyncio.run(instance.start("ch", 111, 222))
    before = len(api["requests"])
    with pytest.raises(ApiError):
        asyncio.run(instance.stop("session-id"))
    assert api["requests"][before:] == [STOP_URL.format("session-id")]  # one attempt, no other endpoint

    api["stop"] = STOPPING
    asyncio.run(instance.stop("session-id"))
    assert len(api["requests"]) == before + 2
