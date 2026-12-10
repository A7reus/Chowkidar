"""Refresh stored evidence chunks in place: add LLM contexts and/or re-embed.

Ingestion keeps the template header when no model answers (quota, timeouts,
provider overload). This backfill revisits those chunks later, retrying after
the provider cooldown, and rewrites ``content``, ``embedding`` and
``search_vector`` without changing chunk ids, so citations that risks hold
(``risk_evidence.evidence_chunk_id``) stay valid. It is also how a deployment
moves its stored vectors to a new embedding backend.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.db.models import EvidenceChunk
from app.rag.contextual import generate_chunk_contexts
from app.rag.embeddings import get_embedding_service


def split_chunk(content: str) -> tuple[list[str], str]:
    """Split stored chunk content into header lines (minus any context) and body."""
    header, separator, body = content.partition("\n\n")
    if not separator:
        return [], content
    lines = [line for line in header.splitlines() if not line.startswith("Context: ")]
    if not lines or not lines[0].startswith("Document: "):
        return [], content
    return lines, body


def compose_chunk(header_lines: list[str], context: str | None, body: str) -> str:
    if not header_lines:
        return body  # not a contextual chunk; leave it as stored
    lines = list(header_lines)
    if context:
        lines.append(f"Context: {context}")
    return "\n".join(lines) + "\n\n" + body


async def refresh_evidence(
    session: AsyncSession,
    *,
    contextualize: bool = True,
    reembed: bool = False,
    max_attempts: int = 3,
    retry_wait_seconds: float | None = None,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    log: Callable[[str], None] = print,
) -> dict[str, int]:
    settings = get_settings()
    wait = (
        retry_wait_seconds
        if retry_wait_seconds is not None
        else settings.llm_provider_cooldown_seconds + 1
    )
    service = get_embedding_service()
    chunks = (
        (
            await session.execute(
                select(EvidenceChunk)
                .options(selectinload(EvidenceChunk.signal))
                .where(EvidenceChunk.signal_id.is_not(None))
                .order_by(EvidenceChunk.created_at)
            )
        )
        .scalars()
        .all()
    )
    groups: dict[Any, list[EvidenceChunk]] = defaultdict(list)
    for chunk in chunks:
        groups[chunk.signal_id].append(chunk)

    counts = {"signals": len(groups), "contextualized": 0, "reembedded": 0, "failed": 0}
    for group in groups.values():
        signal = group[0].signal
        if signal is None:
            continue
        parsed = [split_chunk(chunk.content) for chunk in group]
        needs_context = contextualize and any(
            (chunk.extra or {}).get("contextual") != "llm" for chunk in group
        )
        new_contents: list[str] | None = None
        context_meta: dict[str, Any] = {}
        if needs_context:
            for attempt in range(1, max_attempts + 1):
                contexts, context_meta = await generate_chunk_contexts(
                    title=signal.title,
                    raw_text=signal.raw_text,
                    pieces=[body for _header, body in parsed],
                )
                if contexts is not None:
                    new_contents = [
                        compose_chunk(header, contexts[index], body)
                        for index, (header, body) in enumerate(parsed)
                    ]
                    break
                reason = context_meta.get("contextual_fallback", "unknown")
                log(
                    f"  context attempt {attempt}/{max_attempts} failed for {signal.title!r}: {reason}"
                )
                if (
                    context_meta.get("contextual") == "template"
                    and "contextual_fallback" not in context_meta
                ):
                    break  # template mode configured; nothing to retry
                if attempt < max_attempts:
                    await sleep(wait)
            if new_contents is None:
                counts["failed"] += 1

        if new_contents is None and not reembed:
            continue
        contents = new_contents or [chunk.content for chunk in group]
        vectors = service.embed_texts(contents)
        for index, chunk in enumerate(group):
            metadata = dict(chunk.extra or {})
            if new_contents is not None:
                metadata.pop("contextual_fallback", None)
                metadata.update(context_meta)
            metadata["embedding_backend"] = service.last_mode
            chunk.content = contents[index]
            chunk.embedding = vectors[index]
            chunk.search_vector = func.to_tsvector("english", contents[index])
            chunk.extra = metadata
        if new_contents is not None:
            counts["contextualized"] += 1
        if reembed or new_contents is not None:
            counts["reembedded"] += len(group)
        await session.commit()
        log(f"  refreshed {len(group)} chunk(s) for {signal.title!r}")
    return counts
