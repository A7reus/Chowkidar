"""Public, read-only system status for the /docs page.

Everything here is an aggregate: counts, modes, timestamps, metric values and a
hash prefix. It never returns risk titles, supplier or buyer names, quotes,
user identities, prompts or error strings. The result is cached in-process for
``PUBLIC_STATUS_CACHE_SECONDS`` so the endpoint cannot be used to load the
database, and the router applies a per-client rate limit on top.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors import live_connector_keys
from app.core.audit import verify_audit_events
from app.core.config import get_settings
from app.db.models import (
    AgentRun,
    Approval,
    AuditEvent,
    EvalRun,
    EvidenceChunk,
    Obligation,
    RemediationAction,
    ReportRun,
    Risk,
    Signal,
    Source,
)
from app.schemas import (
    PublicAudit,
    PublicCounts,
    PublicEval,
    PublicModes,
    PublicPipelineRun,
    PublicSourceSync,
    PublicStatus,
)
from app.services.scheduler import scheduler_next_run_at, scheduler_running

APP_VERSION = "0.1.0"
PRIORITIES = ("critical", "high", "medium", "low")


def _revision() -> str | None:
    return (os.getenv("RENDER_GIT_COMMIT") or os.getenv("GIT_COMMIT") or "")[:12] or None


def _modes() -> PublicModes:
    settings = get_settings()
    return PublicModes(
        auth_mode=settings.auth_mode,
        demo_mode=settings.demo_enabled,
        llm_mode=settings.llm_mode,
        llm_live_ready=settings.llm_live_ready,
        llm_local_enabled=settings.local_runtime_enabled,
        data_mode=settings.data_mode,
        embedding_mode=settings.embedding_mode,
        rag_contextual_mode=settings.rag_contextual_mode,
        storage_backend=settings.storage_backend,
        live_connectors=live_connector_keys(),
        scheduler_enabled=settings.enable_scheduler,
        scheduler_running=scheduler_running(),
        scheduler_next_run_at=scheduler_next_run_at(),
    )


async def _count(session: AsyncSession, model: Any, *where: Any) -> int:
    stmt = select(func.count()).select_from(model)
    for clause in where:
        stmt = stmt.where(clause)
    return int((await session.execute(stmt)).scalar_one())


async def _counts(session: AsyncSession) -> PublicCounts:
    by_priority = dict(
        (
            await session.execute(
                select(Risk.priority, func.count())
                .where(Risk.status != "closed")
                .group_by(Risk.priority)
            )
        ).all()
    )
    return PublicCounts(
        sources=await _count(session, Source),
        signals=await _count(session, Signal),
        signals_set_aside=await _count(session, Signal, Signal.status == "not_applicable"),
        evidence_chunks=await _count(session, EvidenceChunk),
        obligations=await _count(session, Obligation),
        risks=await _count(session, Risk),
        open_risks=await _count(session, Risk, Risk.status != "closed"),
        risks_by_priority={key: int(by_priority.get(key, 0)) for key in PRIORITIES},
        verified_risks=await _count(session, Risk, Risk.verification_status == "verified"),
        remediation_actions=await _count(session, RemediationAction),
        approvals_pending=await _count(session, Approval, Approval.status == "pending"),
        approvals_decided=await _count(session, Approval, Approval.status != "pending"),
        reports=await _count(session, ReportRun),
        agent_runs=await _count(session, AgentRun),
    )


def _metric(metrics: dict[str, Any], key: str) -> float:
    try:
        return float(metrics.get(key) or 0.0)
    except (TypeError, ValueError):
        return 0.0


async def _latest_eval(session: AsyncSession) -> PublicEval | None:
    latest = (
        await session.execute(select(EvalRun).order_by(EvalRun.created_at.desc()).limit(1))
    ).scalar_one_or_none()
    if latest is None:
        return None
    metrics = latest.metrics or {}
    total = int(metrics.get("total_cases") or 0)
    passed = int(metrics.get("passed_cases") or 0)
    generated_at = latest.created_at
    raw_generated = metrics.get("generated_at")
    if isinstance(raw_generated, str) and raw_generated:
        with contextlib.suppress(ValueError):
            generated_at = datetime.fromisoformat(raw_generated)
    return PublicEval(
        name=str(metrics.get("name") or latest.name),
        total_cases=total,
        passed_cases=passed,
        pass_rate=round(passed / total, 4) if total else 0.0,
        extraction_accuracy=_metric(metrics, "extraction_accuracy"),
        citation_coverage=_metric(metrics, "citation_coverage"),
        verifier_pass_rate=_metric(metrics, "verifier_pass_rate"),
        no_legal_advice_rate=_metric(metrics, "no_legal_advice_rate"),
        priority_agreement=_metric(metrics, "priority_agreement"),
        generated_at=generated_at,
    )


async def _audit(session: AsyncSession) -> PublicAudit:
    events = list(
        (await session.execute(select(AuditEvent).order_by(AuditEvent.seq.asc())))
        .scalars()
        .all()
    )
    result = verify_audit_events(events)
    head = result.get("head")
    return PublicAudit(
        valid=bool(result["valid"]),
        events=int(result["events"]),
        head_prefix=str(head)[:12] if head else None,
        last_event_at=events[-1].created_at if events else None,
    )


async def _last_run(session: AsyncSession) -> PublicPipelineRun | None:
    run = (
        await session.execute(select(AgentRun).order_by(AgentRun.started_at.desc()).limit(1))
    ).scalar_one_or_none()
    if run is None:
        return None
    output = run.output or {}
    raw_counts = output.get("counts") or {}
    counts = {
        str(key): int(value)
        for key, value in raw_counts.items()
        if isinstance(value, int | float) and not isinstance(value, bool)
    }
    mode = output.get("mode") or (run.input or {}).get("mode")
    return PublicPipelineRun(
        status=run.status,
        mode=str(mode) if mode else None,
        started_at=run.started_at,
        finished_at=run.finished_at,
        counts=counts,
    )


async def _sources(session: AsyncSession) -> list[PublicSourceSync]:
    rows = list((await session.execute(select(Source).order_by(Source.name))).scalars().all())
    return [
        PublicSourceSync(
            stream_key=row.stream_key,
            name=row.name,
            jurisdiction=row.jurisdiction,
            connector_key=row.connector_key,
            status=row.status,
            last_sync_mode=row.last_sync_mode,
            last_synced_at=row.last_synced_at,
        )
        for row in rows
    ]


async def build_public_status(session: AsyncSession | None) -> PublicStatus:
    settings = get_settings()
    base: dict[str, Any] = {
        "app": settings.app_name,
        "version": APP_VERSION,
        "revision": _revision(),
        "modes": _modes(),
        "generated_at": datetime.now(UTC),
        "cache_seconds": settings.public_status_cache_seconds,
    }
    if session is None:
        return PublicStatus(status="degraded", database="unavailable", **base)
    try:
        return PublicStatus(
            status="ok",
            database="ok",
            counts=await _counts(session),
            evals=await _latest_eval(session),
            audit=await _audit(session),
            last_pipeline_run=await _last_run(session),
            sources=await _sources(session),
            **base,
        )
    except Exception:  # noqa: BLE001 - a public page must degrade, not 500
        await session.rollback()
        return PublicStatus(status="degraded", database="unavailable", **base)


class _StatusCache:
    def __init__(self) -> None:
        self.value: PublicStatus | None = None
        self.expires_at = 0.0
        self.lock = asyncio.Lock()

    def reset(self) -> None:
        self.value = None
        self.expires_at = 0.0


status_cache = _StatusCache()


async def get_public_status(session_factory: Any) -> PublicStatus:
    """Return the cached status, rebuilding it at most once per TTL."""
    ttl = get_settings().public_status_cache_seconds
    now = time.monotonic()
    if status_cache.value is not None and now < status_cache.expires_at:
        return status_cache.value
    async with status_cache.lock:
        now = time.monotonic()
        if status_cache.value is not None and now < status_cache.expires_at:
            return status_cache.value
        try:
            async with session_factory() as session:
                value = await build_public_status(session)
        except Exception:  # noqa: BLE001 - database unreachable
            value = await build_public_status(None)
        status_cache.value = value
        # Cache a degraded result briefly too, so an outage is not hammered.
        status_cache.expires_at = now + (ttl if value.status == "ok" else min(ttl, 5))
        return value
