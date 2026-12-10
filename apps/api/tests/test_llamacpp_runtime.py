"""llama.cpp as a second local runtime.

``llama-server`` exposes an OpenAI-compatible API, so the client routes
``llamacpp/<alias>`` models through LiteLLM's ``openai/`` provider with the
server's base URL. No server is contacted: ``acompletion`` is faked.
"""

from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import Any

import pytest
from app.agents.llm import LLMClient, is_llamacpp_model, is_local_model
from app.core.config import Settings
from pydantic import ValidationError

VALID_JSON = '{"ok": true}'


def _settings(**values: object) -> Settings:
    return Settings(_env_file=None, **values)  # pyright: ignore[reportCallIssue]


def _client(**values: object) -> LLMClient:
    client = LLMClient()
    client.settings = _settings(**values)
    return client


@pytest.fixture
def fake_litellm(monkeypatch: pytest.MonkeyPatch):
    calls: list[dict[str, Any]] = []
    failing: set[str] = set()

    async def acompletion(**kwargs: Any) -> SimpleNamespace:
        calls.append(kwargs)
        if kwargs["model"] in failing:
            raise ConnectionError("down")
        message = SimpleNamespace(content=VALID_JSON, reasoning_content=None)
        usage = SimpleNamespace(prompt_tokens=5, completion_tokens=3)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)

    # A stub module, not the real litellm: importing litellm runs load_dotenv()
    # and would leak the repo .env into later tests.
    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=acompletion))
    return SimpleNamespace(calls=calls, failing=failing)


def test_model_id_helpers() -> None:
    assert is_llamacpp_model("llamacpp/qwen2.5-3b-instruct")
    assert is_local_model("llamacpp/qwen2.5-3b-instruct")
    assert not is_llamacpp_model("ollama/qwen2.5:3b")
    assert LLMClient._litellm_model("llamacpp/qwen") == "openai/qwen"
    assert LLMClient._litellm_model("gemini/gemini-3.5-flash") == "gemini/gemini-3.5-flash"


def test_bare_alias_is_normalised() -> None:
    assert _settings(llamacpp_model="qwen").llamacpp_model_name == "llamacpp/qwen"


def test_local_only_accepts_llamacpp_without_ollama() -> None:
    settings = _settings(llm_mode="live", llm_local_only=True, llamacpp_enabled=True)
    assert settings.llm_live_ready is True
    assert settings.local_runtimes == ["llama.cpp"]


def test_local_only_still_requires_a_local_runtime() -> None:
    with pytest.raises(ValidationError, match="LLAMACPP_ENABLED"):
        _settings(llm_mode="live", llm_local_only=True)


def test_both_runtimes_are_reported() -> None:
    settings = _settings(ollama_enabled=True, llamacpp_enabled=True)
    assert settings.local_runtimes == ["ollama", "llama.cpp"]


def test_llamacpp_only_serves_every_role() -> None:
    client = _client(llm_mode="live", llm_local_only=True, llamacpp_enabled=True)
    for purpose in ("extraction", "verification", "triage", "contextualize"):
        assert client.model_for_purpose(purpose) == "llamacpp/qwen2.5-3b-instruct"


def test_llamacpp_is_not_in_the_chain_when_disabled() -> None:
    client = _client(llm_mode="live", ollama_enabled=True)
    assert all(not is_llamacpp_model(m) for m in client.local_models())


async def test_request_goes_to_llama_server_via_openai_route(fake_litellm) -> None:
    client = _client(
        llm_mode="live",
        llm_local_only=True,
        llamacpp_enabled=True,
        llamacpp_base_url="http://127.0.0.1:8089/v1",
    )
    parsed, result = await client.complete_json(system="s", user="u", purpose="triage")
    call = fake_litellm.calls[0]
    assert call["model"] == "openai/qwen2.5-3b-instruct"
    assert call["api_base"] == "http://127.0.0.1:8089/v1"
    assert call["api_key"]
    assert parsed == {"ok": True}
    assert result.model == "llamacpp/qwen2.5-3b-instruct"
    assert result.provider == "llamacpp"


async def test_ollama_falls_back_to_llamacpp(fake_litellm) -> None:
    client = _client(
        llm_mode="live",
        llm_local_only=True,
        ollama_enabled=True,
        llamacpp_enabled=True,
        ollama_model="ollama/qwen2.5:3b",
    )
    fake_litellm.failing.add("ollama/qwen2.5:3b")
    _, result = await client.complete_json(system="s", user="u", purpose="extraction")
    assert result.model == "llamacpp/qwen2.5-3b-instruct"
    assert result.fallback_used is True
    assert [c["model"] for c in fake_litellm.calls] == [
        "ollama/qwen2.5:3b",
        "openai/qwen2.5-3b-instruct",
    ]
