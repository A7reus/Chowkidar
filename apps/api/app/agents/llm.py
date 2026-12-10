from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from app.core.config import get_settings
from app.core.security import redact_pii


class LLMUnavailable(RuntimeError):
    pass


@dataclass
class LLMResult:
    content: str
    model: str
    provider: str
    latency_ms: int
    prompt_tokens: int = 0
    completion_tokens: int = 0
    fallback_used: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


# Agent purpose -> local model role. Reasoning models (DeepSeek-R1) do the
# chain-of-thought verification; small instruction models do triage.
LOCAL_ROLE_FOR_PURPOSE = {
    "extraction": "extraction",
    "verification": "reasoning",
    "report": "reasoning",
    "rationale": "triage",
    "classification": "triage",
    "triage": "triage",
    "contextualize": "triage",
}

_THINK_RE = re.compile(r"<think>(.*?)</think>", flags=re.DOTALL | re.IGNORECASE)


def is_llamacpp_model(model: str) -> bool:
    return model.startswith("llamacpp/")


def is_local_model(model: str) -> bool:
    return model.startswith(("ollama/", "ollama_chat/")) or is_llamacpp_model(model)


def split_reasoning(text: str) -> tuple[str, str]:
    """Separate DeepSeek-R1 style ``<think>`` blocks from the answer.

    Returns ``(answer, reasoning)``. An unterminated ``<think>`` (the model ran
    out of tokens mid-thought) leaves no answer.
    """
    reasoning = "\n".join(part.strip() for part in _THINK_RE.findall(text))
    answer = _THINK_RE.sub("", text)
    lowered = answer.lower()
    if "<think>" in lowered:
        start = lowered.index("<think>")
        reasoning = "\n".join(filter(None, [reasoning, answer[start + 7 :].strip()]))
        answer = answer[:start]
    return answer.strip(), reasoning


def _strip_json_fences(text: str) -> str:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


class LLMClient:
    def __init__(self) -> None:
        self.settings = get_settings()
        self._cooldown_until: dict[str, float] = {}

    @property
    def live_enabled(self) -> bool:
        return self.settings.llm_mode in {"live", "hybrid"} and self.settings.llm_live_ready

    @staticmethod
    def _provider(model: str) -> str:
        return model.split("/", 1)[0]

    @classmethod
    def _cooldown_key(cls, model: str) -> str:
        # Local models cool down individually: a model that is not pulled must
        # not block the other models served by the same local runtime.
        return model if is_local_model(model) else cls._provider(model)

    def _is_cooling(self, model: str) -> bool:
        until = self._cooldown_until.get(self._cooldown_key(model))
        return until is not None and time.monotonic() < until

    def _start_cooldown(self, model: str) -> None:
        self._cooldown_until[self._cooldown_key(model)] = (
            time.monotonic() + self.settings.llm_provider_cooldown_seconds
        )

    def _clear_cooldown(self, model: str) -> None:
        self._cooldown_until.pop(self._cooldown_key(model), None)

    def local_model_for_purpose(self, purpose: str) -> str:
        if not self.settings.ollama_enabled and self.settings.llamacpp_enabled:
            # llama-server serves one model, so every role uses it.
            return self.settings.llamacpp_model_name
        role = LOCAL_ROLE_FOR_PURPOSE.get(purpose, "extraction")
        return self.settings.ollama_role_models[role]

    def local_models(self) -> list[str]:
        """Distinct local models in routing order.

        Ollama's default model first, then its per-role models, then the
        llama.cpp model when that runtime is enabled.
        """
        models = [self.settings.ollama_model, *self.settings.ollama_role_models.values()]
        if self.settings.llamacpp_enabled:
            models.append(self.settings.llamacpp_model_name)
        return list(dict.fromkeys(m for m in models if m))

    def is_configured(self, model: str) -> bool:
        """A provider is only worth trying when it has a key or is a local runtime."""
        if is_llamacpp_model(model):
            return self.settings.llamacpp_enabled
        if is_local_model(model):
            return self.settings.ollama_enabled
        if self.settings.llm_local_only:
            return False
        return self.api_key_for(model) is not None

    def model_for_purpose(self, purpose: str) -> str:
        if self.settings.llm_local_only or (
            self.settings.llm_prefer_local and self.settings.local_runtime_enabled
        ):
            return self.local_model_for_purpose(purpose)
        if purpose in {"classification", "triage"}:
            return self.settings.groq_model
        if purpose in {"verification", "report"}:
            return self.settings.gemini_pro_model
        return self.settings.gemini_flash_model

    def fallback_models(self, primary: str) -> list[str]:
        cloud = [self.settings.gemini_flash_model, self.settings.groq_model]
        # Local-first routing tries the rest of the local suite before cloud.
        models = (
            [*self.local_models(), *cloud]
            if is_local_model(primary)
            else [*cloud, *self.local_models()]
        )
        return [
            model
            for model in dict.fromkeys(models)
            if model != primary and self.is_configured(model)
        ]

    @staticmethod
    def _litellm_model(model: str) -> str:
        """llama-server speaks the OpenAI API, so LiteLLM routes it as ``openai/``."""
        if is_llamacpp_model(model):
            return "openai/" + model.removeprefix("llamacpp/")
        return model

    def api_key_for(self, model: str) -> str | None:
        if model.startswith("gemini/"):
            return self.settings.gemini_api_key or None
        if model.startswith("groq/"):
            return self.settings.groq_api_key or None
        return None

    async def complete(
        self,
        *,
        system: str,
        user: str,
        purpose: str = "extraction",
        json_mode: bool = True,
        timeout_seconds: int | None = None,
    ) -> LLMResult:
        if not self.live_enabled:
            raise LLMUnavailable("LLM_MODE=mock; deterministic agent path in use")
        safe_user, _redactions = redact_pii(user)
        primary = self.model_for_purpose(purpose)
        candidates = [primary, *self.fallback_models(primary)]
        available = [
            model
            for model in candidates
            if self.is_configured(model) and not self._is_cooling(model)
        ]
        if not available:
            raise LLMUnavailable(
                "No configured live LLM provider is available "
                "(missing key, Ollama disabled, local-only mode, or cooldown)"
            )
        errors: list[str] = []
        for model in available:
            try:
                from litellm import acompletion

                started = time.perf_counter()
                kwargs: dict[str, Any] = {
                    "model": self._litellm_model(model),
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": safe_user},
                    ],
                    "timeout": timeout_seconds or self.settings.llm_timeout_seconds,
                    "temperature": 0.1,
                }
                if json_mode:
                    kwargs["response_format"] = {"type": "json_object"}
                api_key = self.api_key_for(model)
                if api_key:
                    kwargs["api_key"] = api_key
                if is_llamacpp_model(model):
                    kwargs["api_base"] = self.settings.llamacpp_base_url
                    # llama-server only checks a key when started with --api-key.
                    kwargs["api_key"] = "sk-no-key-required"
                elif is_local_model(model):
                    kwargs["api_base"] = self.settings.ollama_base_url
                response = await acompletion(**kwargs)
                latency_ms = int((time.perf_counter() - started) * 1000)
                message = response.choices[0].message  # pyright: ignore[reportAttributeAccessIssue]
                content, reasoning = split_reasoning(message.content or "")
                provider_reasoning = getattr(message, "reasoning_content", None)
                if isinstance(provider_reasoning, str) and provider_reasoning.strip():
                    reasoning = "\n".join(filter(None, [provider_reasoning.strip(), reasoning]))
                usage = getattr(response, "usage", None)
                self._clear_cooldown(model)
                return LLMResult(
                    content=content,
                    model=model,
                    provider=self._provider(model),
                    latency_ms=latency_ms,
                    prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                    completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
                    fallback_used=model != primary,
                    metadata={"reasoning_chars": len(reasoning)} if reasoning else {},
                )
            except Exception as exc:
                self._start_cooldown(model)
                errors.append(f"{model}: {type(exc).__name__}")
        raise LLMUnavailable("; ".join(errors[-3:]))

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        purpose: str = "extraction",
        timeout_seconds: int | None = None,
    ) -> tuple[dict[str, Any], LLMResult]:
        result = await self.complete(
            system=system,
            user=user,
            purpose=purpose,
            json_mode=True,
            timeout_seconds=timeout_seconds,
        )
        try:
            parsed = json.loads(_strip_json_fences(result.content))
        except json.JSONDecodeError as exc:
            raise LLMUnavailable(f"Model returned invalid JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise LLMUnavailable("Model returned a non-object JSON value")
        return parsed, result


_llm_client: LLMClient | None = None


def get_llm_client() -> LLMClient:
    global _llm_client
    if _llm_client is None:
        _llm_client = LLMClient()
    return _llm_client
