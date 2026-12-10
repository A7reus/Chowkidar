from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence

from app.core.config import get_settings

TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)


def mock_embedding(text: str, dim: int = 1024) -> list[float]:
    """Deterministic hash embedding for offline mode.

    It is not semantically meaningful, but it keeps the pgvector path,
    dimensions, and API contract identical to live mode.
    """
    vector = [0.0] * dim
    tokens = TOKEN_RE.findall(text.lower())
    if not tokens:
        return vector
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [value / norm for value in vector]


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    if not left or not right:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=False))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def lexical_overlap(query: str, document: str) -> float:
    query_tokens = set(TOKEN_RE.findall(query.lower()))
    doc_tokens = set(TOKEN_RE.findall(document.lower()))
    if not query_tokens:
        return 0.0
    return len(query_tokens & doc_tokens) / len(query_tokens)


def _normalize(vector: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return [float(value) for value in vector]
    return [float(value) / norm for value in vector]


class EmbeddingService:
    """Embeddings with three backends and a deterministic fallback.

    - ``mock``: hash embeddings, offline and reproducible (not semantic).
    - ``live``: local BGE-M3 + BGE reranker through FlagEmbedding.
    - ``api``: hosted embedding model through LiteLLM (default Gemini
      ``gemini-embedding-001`` truncated to ``EMBEDDING_DIM``), suitable for a
      small cloud instance that cannot hold BGE-M3 in memory.

    ``last_mode`` reports what actually produced the most recent vectors, so a
    provider failure that falls back to hash embeddings is never hidden.
    """

    def __init__(self) -> None:
        self.settings = get_settings()
        self._model = None
        self._reranker = None
        self._live_ready = False
        self._load_attempted = False
        self.last_mode = "mock"

    def _load(self) -> None:
        if self._load_attempted:
            return
        self._load_attempted = True
        if self.settings.embedding_mode == "api":
            self._live_ready = bool(self.settings.embedding_api_key)
            return
        if self.settings.embedding_mode != "live":
            return
        try:
            from FlagEmbedding import BGEM3FlagModel, FlagReranker  # type: ignore[import-not-found]

            self._model = BGEM3FlagModel(self.settings.embedding_model, use_fp16=False)
            self._reranker = FlagReranker(self.settings.reranker_model, use_fp16=False)
            self._live_ready = True
        except Exception:
            self._live_ready = False

    @property
    def live_ready(self) -> bool:
        self._load()
        return self._live_ready

    @property
    def backend(self) -> str:
        """The configured semantic backend when it is ready, otherwise ``mock``."""
        return self.settings.embedding_mode if self.live_ready else "mock"

    def _embed_api(self, texts: list[str]) -> list[list[float]]:
        from litellm import embedding

        vectors: list[list[float]] = []
        batch = max(1, self.settings.embedding_api_batch_size)
        for start in range(0, len(texts), batch):
            response = embedding(
                model=self.settings.embedding_api_model,
                input=texts[start : start + batch],
                dimensions=self.settings.embedding_dim,
                api_key=self.settings.embedding_api_key,
                timeout=self.settings.llm_timeout_seconds,
            )
            for item in response.data:
                raw = item["embedding"] if isinstance(item, dict) else item.embedding
                vectors.append(_normalize(raw))
        if len(vectors) != len(texts) or any(
            len(vector) != self.settings.embedding_dim for vector in vectors
        ):
            raise ValueError("embedding provider returned unexpected shape")
        return vectors

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self._load()
        if not texts:
            return []
        if self._live_ready and self.settings.embedding_mode == "api":
            try:
                vectors = self._embed_api(texts)
                self.last_mode = "api"
                return vectors
            except Exception:
                self.last_mode = "mock"
                return [mock_embedding(text, self.settings.embedding_dim) for text in texts]
        if self._live_ready and self._model is not None:
            output = self._model.encode(
                texts,
                batch_size=8,
                max_length=1024,
                return_dense=True,
                return_sparse=False,
                return_colbert_vecs=False,
            )
            dense = output["dense_vecs"]
            self.last_mode = "live"
            return [list(map(float, vector)) for vector in dense]
        self.last_mode = "mock"
        return [mock_embedding(text, self.settings.embedding_dim) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_texts([text])[0]

    def rerank(
        self,
        query: str,
        documents: list[str],
        top_k: int = 5,
        *,
        query_embedding: Sequence[float] | None = None,
        document_embeddings: Sequence[Sequence[float] | None] | None = None,
    ) -> list[tuple[int, float]]:
        self._load()
        if self._live_ready and self._reranker is not None and documents:
            pairs = [[query, document] for document in documents]
            scores = self._reranker.compute_score(pairs, normalize=True)
            if isinstance(scores, float):
                scores = [scores]
            ranked = sorted(enumerate(scores), key=lambda item: item[1], reverse=True)
            return [(index, float(score)) for index, score in ranked[:top_k]]
        semantic = (
            self.last_mode == "api"
            and query_embedding is not None
            and document_embeddings is not None
            and len(document_embeddings) == len(documents)
        )
        ranked = []
        for index, document in enumerate(documents):
            lexical = lexical_overlap(query, document)
            if semantic:
                vector = document_embeddings[index]  # type: ignore[index]
                cosine = cosine_similarity(query_embedding, vector) if vector is not None else 0.0  # type: ignore[arg-type]
                ranked.append((index, 0.6 * max(cosine, 0.0) + 0.4 * lexical))
            else:
                ranked.append((index, lexical))
        ranked.sort(key=lambda item: item[1], reverse=True)
        return ranked[:top_k]


_embedding_service: EmbeddingService | None = None


def get_embedding_service() -> EmbeddingService:
    global _embedding_service
    if _embedding_service is None:
        _embedding_service = EmbeddingService()
    return _embedding_service
