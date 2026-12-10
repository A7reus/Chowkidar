"""Enrich a signal with the live text of its source page via the Fetch MCP server.

The fetched text is stored beside the cited evidence, never in place of it:
``Signal.raw_text`` stays the evidence the pipeline extracts and cites from,
and the fetched page goes to ``Signal.extra["enrichment"]`` with provenance.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.auth import UserContext
from app.core.config import Settings, get_settings
from app.db.models import Signal
from app.mcp.clients import fetch_client
from app.mcp.clients.fetch_client import FetchMCPError, FetchResult
from app.schemas import SignalEnrichmentOut

EXCERPT_CHARS = 600


class SignalNotFoundError(LookupError):
    pass


class SignalHasNoURLError(ValueError):
    pass


def _enrichment_record(result: FetchResult, fetched_at: datetime) -> dict[str, object]:
    return {
        "text": result.text,
        "url": result.url,
        "fetched_at": fetched_at.isoformat(),
        "via": result.via,
        "server": result.server_name,
        "server_version": result.server_version,
        "transport": result.transport,
        "tool": result.tool,
        "chars": result.chars,
        "truncated": result.truncated,
        "elapsed_ms": result.elapsed_ms,
        "pii_redactions": result.pii_redactions,
        "prompt_injection_suspected": result.prompt_injection_suspected,
        "note": "Fetched page text for analyst context; not cited evidence.",
    }


async def enrich_signal(
    session: AsyncSession,
    signal_id: uuid.UUID,
    actor: UserContext,
    *,
    settings: Settings | None = None,
) -> SignalEnrichmentOut:
    """Fetch the signal's source URL through the Fetch MCP server and store it.

    Raises ``SignalNotFoundError``, ``SignalHasNoURLError`` or a
    ``FetchMCPError`` subclass. A failed fetch is audited (the caller commits)
    and re-raised so the API never reports a fake success.
    """
    settings = settings or get_settings()
    signal = (
        await session.execute(select(Signal).where(Signal.id == signal_id))
    ).scalar_one_or_none()
    if signal is None:
        raise SignalNotFoundError(str(signal_id))
    if not signal.url:
        raise SignalHasNoURLError("Signal has no source URL to fetch")

    try:
        result = await fetch_client.fetch_via_mcp(signal.url, settings=settings)
    except fetch_client.FetchMCPDisabledError:
        raise
    except FetchMCPError as exc:
        await record_audit(
            session,
            actor=actor,
            action="signal.enrich_failed",
            entity_type="signal",
            entity_id=str(signal.id),
            payload={
                "url": signal.url,
                "via": fetch_client.VIA,
                "error": type(exc).__name__,
                "detail": str(exc)[:300],
            },
        )
        raise

    fetched_at = datetime.now(UTC)
    # Reassign (not mutate) so SQLAlchemy detects the JSONB change.
    signal.extra = {**(signal.extra or {}), "enrichment": _enrichment_record(result, fetched_at)}
    await session.flush()
    await record_audit(
        session,
        actor=actor,
        action="signal.enriched",
        entity_type="signal",
        entity_id=str(signal.id),
        payload={
            "url": result.url,
            "via": result.via,
            "server": result.server_name,
            "server_version": result.server_version,
            "transport": result.transport,
            "tool": result.tool,
            "chars": result.chars,
            "truncated": result.truncated,
            "elapsed_ms": result.elapsed_ms,
            "pii_redactions": result.pii_redactions,
            "prompt_injection_suspected": result.prompt_injection_suspected,
        },
    )
    return SignalEnrichmentOut(
        signal_id=signal.id,
        url=result.url,
        via=result.via,
        server=result.server_name,
        server_version=result.server_version,
        transport=result.transport,
        tool=result.tool,
        chars=result.chars,
        truncated=result.truncated,
        elapsed_ms=result.elapsed_ms,
        fetched_at=fetched_at,
        pii_redactions=result.pii_redactions,
        prompt_injection_suspected=result.prompt_injection_suspected,
        excerpt=result.text[:EXCERPT_CHARS],
    )
