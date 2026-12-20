from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.core.config import get_settings
from app.rag.embeddings import cosine_similarity, get_embedding_service


@dataclass
class Chunk:
    content: str
    citation_label: str
    citation_url: str
    section_path: str
    metadata: dict[str, Any]
    embedding: list[float]


HEADING_RE = re.compile(
    r"^(?:(?:article|section|chapter|part|annex|schedule|rule|title)\s+[0-9ivxlcdm]+[a-z]?\b"
    r"|§\s*\d+)",
    re.IGNORECASE,
)
MAX_HEADING_CHARS = 120
SENTENCE_VERB_RE = re.compile(
    r"\b(?:requires?|shall|must|is|are|was|were|has|have|applies|means|includes?)\b",
    re.IGNORECASE,
)


def is_heading(line: str) -> bool:
    """Recognise short legal-structure headings such as ``Article 5 — Due diligence``."""
    stripped = line.strip()
    if (
        not HEADING_RE.match(stripped)
        or len(stripped) > MAX_HEADING_CHARS
        or stripped.endswith((".", ";", ","))
    ):
        return False
    # Avoid treating an unpunctuated sentence such as "Article 7 requires ..."
    # as a heading. A separator or a short label is allowed.
    return not (SENTENCE_VERB_RE.search(stripped) and not re.search(r"[—–:]", stripped))


def split_sections(text: str) -> list[tuple[str, str]]:
    """Split text at recognized legal headings so each section starts a new chunk.

    Returns ``(heading, body)`` pairs. Text before the first heading gets an
    empty heading. Sections vary in size with the source structure; long ones
    are sentence-split afterwards by :func:`split_text`.
    """
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in text.splitlines():
        if is_heading(line):
            sections.append((line.strip(), []))
        else:
            sections[-1][1].append(line)
    result: list[tuple[str, str]] = []
    for heading, lines in sections:
        body = "\n".join(lines).strip()
        if body or heading:
            result.append((heading, body))
    return result


def split_text(text: str, max_chars: int = 1200, overlap: int = 150) -> list[str]:
    cleaned = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    if not cleaned:
        return []
    try:
        from llama_index.core.node_parser import SentenceSplitter

        splitter = SentenceSplitter(chunk_size=max_chars, chunk_overlap=overlap)
        return [chunk.strip() for chunk in splitter.split_text(cleaned) if chunk.strip()]
    except Exception:
        chunks: list[str] = []
        start = 0
        while start < len(cleaned):
            end = min(start + max_chars, len(cleaned))
            chunks.append(cleaned[start:end].strip())
            if end >= len(cleaned):
                break
            # Step back by the overlap, but always move forward.
            start = max(end - overlap, start + 1)
        return [chunk for chunk in chunks if chunk]


SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\"“])")


def split_sentences(text: str) -> list[str]:
    cleaned = " ".join(line.strip() for line in text.splitlines() if line.strip())
    return [sentence.strip() for sentence in SENTENCE_RE.split(cleaned) if sentence.strip()]


def _percentile(values: list[float], percentile: int) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, round((percentile / 100) * (len(ordered) - 1))))
    return ordered[index]


def semantic_split(
    text: str,
    *,
    embed: Callable[[list[str]], list[list[float]]],
    max_chars: int = 1200,
    min_chars: int = 200,
    breakpoint_percentile: int = 80,
    split_above: int | None = None,
) -> list[str]:
    """Split text where meaning shifts, then respect size bounds.

    Adjacent sentences are embedded; a new chunk starts where the cosine
    distance between neighbours is above ``breakpoint_percentile`` of all
    distances in the section (Kamradt-style semantic chunking). Pieces are
    then capped at ``max_chars`` and pieces shorter than ``min_chars`` are
    merged into their neighbour. Text no longer than ``split_above`` (default
    ``max_chars``) is returned as a single piece: a short section is already
    one coherent unit.
    """
    sentences = split_sentences(text)
    if not sentences:
        return []
    limit = max_chars if split_above is None else split_above
    if len(" ".join(sentences)) <= limit or len(sentences) < 3:
        return split_text(text, max_chars=max_chars)
    vectors = embed(sentences)
    distances = [
        1.0 - cosine_similarity(vectors[index], vectors[index + 1])
        for index in range(len(sentences) - 1)
    ]
    threshold = _percentile(distances, breakpoint_percentile)
    groups: list[list[str]] = [[sentences[0]]]
    for index, sentence in enumerate(sentences[1:]):
        current = " ".join(groups[-1])
        semantic_break = distances[index] >= threshold and distances[index] > 0
        if semantic_break or len(current) + len(sentence) + 1 > max_chars:
            groups.append([sentence])
        else:
            groups[-1].append(sentence)
    pieces = [" ".join(group) for group in groups]
    merged: list[str] = []
    for piece in pieces:
        if (
            merged
            and (len(piece) < min_chars or len(merged[-1]) < min_chars)
            and (len(merged[-1]) + len(piece) + 1 <= max_chars)
        ):
            merged[-1] = f"{merged[-1]} {piece}"
        else:
            merged.append(piece)
    return merged


def plan_chunks(
    *, title: str, raw_text: str, section_path: str = "Body"
) -> tuple[list[tuple[str, str]], str]:
    """Return ``(section_path, piece)`` pairs and the chunking strategy used."""
    settings = get_settings()
    service = get_embedding_service()
    strategy = "structure-aware"
    pieces: list[tuple[str, str]] = []
    for heading, body in split_sections(raw_text):
        path = f"{section_path} › {heading}" if heading else section_path
        if settings.rag_semantic_chunking:
            split = semantic_split(
                body,
                embed=service.embed_texts,
                breakpoint_percentile=settings.rag_semantic_breakpoint_percentile,
            )
            if len(split) > 1 or len(split_sentences(body)) >= 3:
                strategy = "structure-aware+semantic"
        else:
            split = split_text(body)
        for piece in split or ([heading] if heading else []):
            pieces.append((path, piece))
    if not pieces:
        pieces = [(section_path, title)]
    return pieces, strategy


def _assemble(
    *,
    title: str,
    jurisdiction: str,
    citation_url: str,
    citation_label: str,
    pieces: list[tuple[str, str]],
    strategy: str,
    contexts: list[str] | None,
    context_meta: dict[str, Any],
    extra: dict[str, Any] | None,
) -> list[Chunk]:
    service = get_embedding_service()
    contextual: list[str] = []
    for index, (path, piece) in enumerate(pieces):
        header = f"Document: {title}\nJurisdiction: {jurisdiction}\nSection: {path}"
        context = (contexts[index] if contexts else "").strip()
        if context:
            header += f"\nContext: {context}"
        contextual.append(f"{header}\n\n{piece}")
    embeddings = service.embed_texts(contextual)
    return [
        Chunk(
            content=contextual[index],
            citation_label=citation_label,
            citation_url=citation_url,
            section_path=path,
            metadata={
                "title": title,
                "jurisdiction": jurisdiction,
                "chunking": strategy,
                "embedding_backend": service.last_mode,
                **context_meta,
                **(extra or {}),
            },
            embedding=embeddings[index],
        )
        for index, (path, _piece) in enumerate(pieces)
    ]


def build_signal_chunks(
    *,
    title: str,
    raw_text: str,
    jurisdiction: str,
    citation_url: str,
    citation_label: str,
    section_path: str = "Body",
    extra: dict[str, Any] | None = None,
) -> list[Chunk]:
    """Synchronous path: structure-aware + semantic chunks with a template context header."""
    pieces, strategy = plan_chunks(title=title, raw_text=raw_text, section_path=section_path)
    return _assemble(
        title=title,
        jurisdiction=jurisdiction,
        citation_url=citation_url,
        citation_label=citation_label,
        pieces=pieces,
        strategy=strategy,
        contexts=None,
        context_meta={"contextual": "template"},
        extra=extra,
    )


async def abuild_signal_chunks(
    *,
    title: str,
    raw_text: str,
    jurisdiction: str,
    citation_url: str,
    citation_label: str,
    section_path: str = "Body",
    extra: dict[str, Any] | None = None,
    contextual: bool = True,
) -> list[Chunk]:
    """Contextual retrieval path used at ingestion.

    With ``RAG_CONTEXTUAL_MODE=llm`` and a live model, one call per document
    returns a short situating context for every chunk, which is prepended
    before embedding and full-text indexing (Anthropic-style contextual
    retrieval). Any failure keeps the template header and records why.
    """
    from app.rag.contextual import generate_chunk_contexts

    # Embedding calls are synchronous (and network-bound in EMBEDDING_MODE=api);
    # run them in a worker thread so ingestion does not stall the event loop.
    pieces, strategy = await asyncio.to_thread(
        plan_chunks, title=title, raw_text=raw_text, section_path=section_path
    )
    if contextual:
        contexts, context_meta = await generate_chunk_contexts(
            title=title, raw_text=raw_text, pieces=[piece for _path, piece in pieces]
        )
    else:
        # Callers opt out for short, high-volume items (feed entries) so one
        # sync cannot spend the free-tier model quota on chunk contexts.
        contexts, context_meta = None, {"contextual": "template", "contextual_fallback": "skipped"}
    return await asyncio.to_thread(
        _assemble,
        title=title,
        jurisdiction=jurisdiction,
        citation_url=citation_url,
        citation_label=citation_label,
        pieces=pieces,
        strategy=strategy,
        contexts=contexts,
        context_meta=context_meta,
        extra=extra,
    )
