from __future__ import annotations

import sys
import types
from typing import Any

import pytest
from app.core.config import get_settings
from app.rag import contextual
from app.rag.chunking import abuild_signal_chunks, semantic_split, split_sentences
from app.rag.embeddings import EmbeddingService

LABOUR = [
    "The regulation prohibits products made with forced labour on the Union market.",
    "Competent authorities may investigate forced labour in supply chains.",
    "Economic operators must provide forced labour information on request.",
    "Forced labour risk indicators include withheld wages and debt bondage.",
]
SHIPPING = [
    "Port workers at Chattogram announced a strike affecting container berths.",
    "Container vessels may wait several days at the port anchorage.",
    "Freight forwarders expect port congestion to delay container exports.",
]


def _topic_embed(texts: list[str]) -> list[list[float]]:
    """Two orthogonal topics so the semantic boundary is unambiguous."""
    vectors = []
    for text in texts:
        lower = text.lower()
        labour = lower.count("labour")
        port = lower.count("port") + lower.count("container") + lower.count("freight")
        vectors.append([float(labour), float(port), 0.1])
    return vectors


def test_split_sentences_keeps_abbreviated_numbers_together() -> None:
    sentences = split_sentences("Article 5 applies. It requires due diligence. (a) Map tier-2.")
    assert sentences == ["Article 5 applies.", "It requires due diligence.", "(a) Map tier-2."]


def test_semantic_split_breaks_at_topic_shift() -> None:
    text = " ".join(LABOUR + SHIPPING)
    pieces = semantic_split(
        text,
        embed=_topic_embed,
        max_chars=2000,
        min_chars=50,
        split_above=0,
        breakpoint_percentile=95,
    )
    assert len(pieces) == 2
    assert pieces[0].startswith("The regulation prohibits")
    assert pieces[1].startswith("Port workers at Chattogram")


def test_semantic_split_respects_max_chars() -> None:
    text = " ".join(LABOUR * 6)
    pieces = semantic_split(text, embed=_topic_embed, max_chars=400, min_chars=50)
    assert all(len(piece) <= 400 for piece in pieces)
    assert len(pieces) > 1


def test_semantic_split_returns_short_text_whole() -> None:
    assert semantic_split("One short sentence.", embed=_topic_embed) == ["One short sentence."]


class _FakeLLM:
    def __init__(self, response: Any = None, error: Exception | None = None) -> None:
        self.live_enabled = True
        self.response = response
        self.error = error
        self.calls = 0

    async def complete_json(self, **_kwargs: Any) -> tuple[dict[str, Any], Any]:
        self.calls += 1
        if self.error:
            raise self.error
        return self.response, types.SimpleNamespace(model="gemini/test")


@pytest.fixture
def llm_mode(monkeypatch: pytest.MonkeyPatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "rag_contextual_mode", "llm")
    return settings


async def _chunks() -> list[Any]:
    return await abuild_signal_chunks(
        title="EU forced-labour ban",
        raw_text="Article 3 — Prohibition\nProducts made with forced labour are prohibited.",
        jurisdiction="EU",
        citation_url="https://eur-lex.europa.eu/x",
        citation_label="EUR-Lex",
    )


@pytest.mark.asyncio
async def test_llm_context_is_prepended_before_embedding(
    monkeypatch: pytest.MonkeyPatch, llm_mode: Any
) -> None:
    fake = _FakeLLM({"contexts": ["From the EU forced-labour regulation, Article 3 prohibition."]})
    monkeypatch.setattr("app.agents.llm.get_llm_client", lambda: fake)
    chunks = await _chunks()
    assert fake.calls == 1
    assert "\nContext: From the EU forced-labour regulation" in chunks[0].content
    assert chunks[0].metadata["contextual"] == "llm"
    assert chunks[0].metadata["context_model"] == "gemini/test"
    assert "Products made with forced labour are prohibited." in chunks[0].content


@pytest.mark.asyncio
async def test_wrong_context_count_falls_back_to_template(
    monkeypatch: pytest.MonkeyPatch, llm_mode: Any
) -> None:
    monkeypatch.setattr(
        "app.agents.llm.get_llm_client", lambda: _FakeLLM({"contexts": []})
    )
    chunks = await _chunks()
    assert "Context:" not in chunks[0].content
    assert chunks[0].metadata["contextual"] == "template"
    assert "wrong number" in chunks[0].metadata["contextual_fallback"]


@pytest.mark.asyncio
async def test_model_failure_falls_back_to_template(
    monkeypatch: pytest.MonkeyPatch, llm_mode: Any
) -> None:
    from app.agents.llm import LLMUnavailable

    monkeypatch.setattr(
        "app.agents.llm.get_llm_client", lambda: _FakeLLM(error=LLMUnavailable("quota"))
    )
    chunks = await _chunks()
    assert chunks[0].metadata["contextual"] == "template"
    assert chunks[0].metadata["contextual_fallback"] == "quota"


@pytest.mark.asyncio
async def test_template_mode_makes_no_model_call(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeLLM({"contexts": ["x"]})
    monkeypatch.setattr("app.agents.llm.get_llm_client", lambda: fake)
    chunks = await _chunks()
    assert fake.calls == 0
    assert chunks[0].metadata["contextual"] == "template"


def test_prompt_numbers_chunks_and_truncates_document() -> None:
    prompt = contextual._user_prompt("T", "x" * 50000, ["a", "b"])
    assert '<chunk index="2">' in prompt
    assert len(prompt) < contextual.MAX_DOCUMENT_CHARS + 500


def _stub_litellm(monkeypatch: pytest.MonkeyPatch, embedding: Any) -> None:
    # Importing the real litellm loads the repo .env into os.environ, which
    # would leak provider keys into later settings-based tests.
    monkeypatch.setitem(sys.modules, "litellm", types.SimpleNamespace(embedding=embedding))


def _api_service(monkeypatch: pytest.MonkeyPatch) -> EmbeddingService:
    settings = get_settings()
    monkeypatch.setattr(settings, "embedding_mode", "api")
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    return EmbeddingService()


def test_api_embeddings_are_normalised(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _api_service(monkeypatch)
    dim = get_settings().embedding_dim
    captured: dict[str, Any] = {}

    def fake_embedding(**kwargs: Any) -> Any:
        captured.update(kwargs)
        return types.SimpleNamespace(
            data=[{"embedding": [3.0] + [0.0] * (dim - 1)} for _ in kwargs["input"]]
        )

    _stub_litellm(monkeypatch, fake_embedding)
    vectors = service.embed_texts(["a", "b"])
    assert service.last_mode == "api"
    assert vectors[0][0] == pytest.approx(1.0)
    assert captured["dimensions"] == dim
    assert captured["model"] == "gemini/gemini-embedding-001"


def test_api_failure_falls_back_to_hash_and_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _api_service(monkeypatch)

    def boom(**_kwargs: Any) -> Any:
        raise RuntimeError("provider down")

    _stub_litellm(monkeypatch, boom)
    vectors = service.embed_texts(["a"])
    assert service.last_mode == "mock"
    assert len(vectors[0]) == get_settings().embedding_dim


def test_api_mode_rerank_uses_vector_similarity(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _api_service(monkeypatch)
    service.last_mode = "api"
    ranked = service.rerank(
        "garment workers",
        ["unrelated words", "unrelated text"],
        top_k=2,
        query_embedding=[1.0, 0.0],
        document_embeddings=[[0.0, 1.0], [1.0, 0.0]],
    )
    assert ranked[0][0] == 1


def test_backfill_replaces_context_line_and_keeps_body() -> None:
    from app.rag.backfill import compose_chunk, split_chunk

    stored = (
        "Document: T\nJurisdiction: EU\nSection: Body\nContext: old\n\nBody line one.\n\nBody two."
    )
    header, body = split_chunk(stored)
    assert header == ["Document: T", "Jurisdiction: EU", "Section: Body"]
    assert body == "Body line one.\n\nBody two."
    rebuilt = compose_chunk(header, "new context", body)
    assert rebuilt == (
        "Document: T\nJurisdiction: EU\nSection: Body\nContext: new context\n\nBody line one.\n\nBody two."
    )


def test_backfill_leaves_unrecognised_content_untouched() -> None:
    from app.rag.backfill import compose_chunk, split_chunk

    header, body = split_chunk("Plain evidence text.\n\nMore.")
    assert header == []
    assert compose_chunk(header, "ctx", body) == "Plain evidence text.\n\nMore."


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response", [{"contexts": "Single context."}, {"contexts": ["Single context.", "extra"]}]
)
async def test_small_model_context_shapes_are_tolerated(
    monkeypatch: pytest.MonkeyPatch, llm_mode: Any, response: dict[str, Any]
) -> None:
    monkeypatch.setattr("app.agents.llm.get_llm_client", lambda: _FakeLLM(response))
    chunks = await _chunks()
    assert chunks[0].metadata["contextual"] == "llm"
    assert "\nContext: Single context.\n" in chunks[0].content
