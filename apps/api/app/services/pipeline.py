from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.pipeline import PIPELINE_NODES, PipelineRunner, pipeline_events
from app.core.audit import record_audit
from app.core.auth import UserContext
from app.db.models import AgentRun
from app.schemas import AgentRunOut, PipelineRunResponse
from app.services import webhooks
from app.services.serializers import agent_run_out

logger = logging.getLogger("chowkidar.pipeline")

WORKFLOW = "ingest_extract_map_score_remediate_verify_repair"

# Background runs started by POST /pipeline/runs. Holding a reference keeps
# the task from being garbage-collected before it finishes.
_background_tasks: set[asyncio.Task[None]] = set()


def background_session_factory() -> Callable[[], Any]:
    """Session factory for background runs (a seam for tests)."""
    from app.db.session import AsyncSessionLocal

    return AsyncSessionLocal


class PipelineAlreadyRunning(RuntimeError):
    def __init__(self, run_id: str) -> None:
        super().__init__(f"Pipeline run {run_id} is already in progress")
        self.run_id = run_id


# Serialises "is a run active?" with registering a new run, so two requests
# cannot both pass the check before either run is open on the event bus.
_start_lock = asyncio.Lock()


async def _open_run(
    session: AsyncSession,
    actor: UserContext,
    source_ids: list[uuid.UUID] | None,
    mode: str,
    signal_ids: list[uuid.UUID] | None = None,
) -> AgentRun:
    """Refuse if a run is active, else commit a new run row and open its stream.

    One run at a time per process, for every entry point: the pipeline writes
    to the shared risk register and the hosted LLM quota is small. The row is
    committed first so a failed run is still recorded.
    """
    async with _start_lock:
        active = pipeline_events.active_run_ids()
        if active:
            raise PipelineAlreadyRunning(active[0])
        run = _new_run(actor, source_ids, mode, signal_ids)
        session.add(run)
        await session.commit()
        pipeline_events.open(str(run.id))
        return run


def _new_run(
    actor: UserContext,
    source_ids: list[uuid.UUID] | None,
    mode: str,
    signal_ids: list[uuid.UUID] | None = None,
) -> AgentRun:
    return AgentRun(
        workflow=WORKFLOW,
        status="running",
        input={
            "source_ids": [str(source_id) for source_id in source_ids] if source_ids else [],
            "signal_ids": [str(signal_id) for signal_id in signal_ids] if signal_ids else [],
            "mode": mode,
            "actor": actor.email,
        },
        output={},
        started_at=datetime.now(UTC),
        trace_id=f"run-{uuid.uuid4().hex[:12]}",
    )


def _bus_sink(run_id: str) -> Callable[[str, dict[str, Any]], None]:
    def sink(type_: str, data: dict[str, Any]) -> None:
        pipeline_events.publish(run_id, type_, data)

    return sink


def done_payload(run: AgentRun) -> dict[str, Any]:
    """Terminal event body: status and aggregates, built from the stored run."""
    output = run.output or {}
    errors = list(output.get("errors") or [])
    return {
        "status": run.status,
        "mode": output.get("mode"),
        "message": output.get("message") or (run.error or ""),
        "counts": dict(output.get("counts") or {}),
        "created_risk_ids": list(output.get("created_risk_ids") or []),
        "error_count": len(errors) + (1 if run.status == "failed" else 0),
        "errors": [str(item)[:240] for item in errors[:3]],
        "repair_attempts": int(output.get("repair_attempts") or 0),
        "trace_id": run.trace_id,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }


async def _execute(
    session: AsyncSession,
    actor: UserContext,
    run: AgentRun,
    *,
    source_ids: list[uuid.UUID] | None,
    mode: str,
    signal_ids: list[uuid.UUID] | None = None,
    on_event: Callable[[str, dict[str, Any]], None] | None = None,
) -> PipelineRunResponse:
    runner = PipelineRunner(session, actor, mode=mode, on_event=on_event)
    if on_event is not None:
        on_event(
            "run_started",
            {
                "trace_id": run.trace_id,
                "mode": runner.mode,
                "requested_mode": mode,
                "nodes": list(PIPELINE_NODES),
            },
        )
    try:
        state = await runner.run(
            source_ids=source_ids, trace_id=run.trace_id, signal_ids=signal_ids
        )
    except Exception as exc:
        run.status = "failed"
        run.error = f"{type(exc).__name__}: {exc}"
        run.finished_at = datetime.now(UTC)
        await record_audit(
            session,
            actor=actor,
            action="pipeline.failed",
            entity_type="agent_run",
            entity_id=str(run.id),
            payload={"trace_id": run.trace_id, "error": run.error, "demo": True},
        )
        await session.flush()
        raise

    persisted = state.get("persisted", [])
    counts = state.get("counts", {})
    errors = state.get("errors", [])
    message = state.get("message", "Pipeline completed.")
    run.status = "completed"
    run.finished_at = datetime.now(UTC)
    run.output = {
        "message": message,
        "counts": counts,
        "created_risk_ids": persisted,
        "errors": errors,
        "mode": runner.mode,
        "repair_attempts": int(state.get("repair_attempts", 0)),
        "routing": state.get("routing", []),
        "verification": [
            {
                "title": item.get("title"),
                "priority": item.get("priority"),
                "status": item.get("verification_status"),
            }
            for item in state.get("verified", [])
        ],
    }
    await session.flush()
    webhooks.pipeline_completed(
        session,
        run_id=str(run.id),
        trace_id=run.trace_id,
        counts=counts,
        errors=len(errors),
        actor_email=actor.email,
    )
    return PipelineRunResponse(
        run=agent_run_out(run),
        message=message,
        counts=counts,
        created_risk_ids=[uuid.UUID(value) for value in persisted],
        errors=errors,
    )


async def run_pipeline(
    session: AsyncSession,
    actor: UserContext,
    *,
    source_ids: list[uuid.UUID] | None,
    mode: str,
    signal_ids: list[uuid.UUID] | None = None,
) -> PipelineRunResponse:
    """Run synchronously and return the result (POST /pipeline/run).

    Progress events are still published, so the run can be replayed from
    GET /pipeline/runs/{id}/events for a while after it finishes.
    """
    run = await _open_run(session, actor, source_ids, mode, signal_ids)
    run_uuid = run.id
    run_id = str(run_uuid)
    sink = _bus_sink(run_id)
    try:
        result = await _execute(
            session,
            actor,
            run,
            source_ids=source_ids,
            mode=mode,
            signal_ids=signal_ids,
            on_event=sink,
        )
    except Exception as exc:
        # Discard the run's partial writes but keep a record of the failure:
        # without this the caller's rollback would also remove the failed run
        # row and its pipeline.failed audit entry.
        error = run.error or f"{type(exc).__name__}: {exc}"
        await session.rollback()
        failed = await _record_failure(session, run_uuid, actor, error)
        _publish_done(run_id, failed or run)
        raise
    _publish_done(run_id, run)
    return result


async def _record_failure(
    session: AsyncSession, run_uuid: uuid.UUID, actor: UserContext, error: str
) -> AgentRun | None:
    try:
        row = await session.get(AgentRun, run_uuid)
        if row is None:
            return None
        row.status = "failed"
        row.error = error
        row.finished_at = datetime.now(UTC)
        await record_audit(
            session,
            actor=actor,
            action="pipeline.failed",
            entity_type="agent_run",
            entity_id=str(row.id),
            payload={"trace_id": row.trace_id, "error": error, "demo": True},
        )
        await session.commit()
        return row
    except Exception:  # noqa: BLE001 - never mask the original pipeline error
        logger.exception("could not record failed pipeline run %s", run_uuid)
        await session.rollback()
        return None


def _publish_done(run_id: str, run: AgentRun) -> None:
    if run.status == "failed":
        pipeline_events.publish(
            run_id, "error", {"message": "Pipeline failed.", "error": (run.error or "")[:240]}
        )
    pipeline_events.publish(run_id, "done", done_payload(run))


async def start_pipeline_run(
    session: AsyncSession,
    actor: UserContext,
    *,
    source_ids: list[uuid.UUID] | None,
    mode: str,
    session_factory: Callable[[], Any] | None = None,
) -> AgentRunOut:
    """Create the run row, then execute it in the background (POST /pipeline/runs).

    One background run at a time per process: the pipeline writes to the
    shared register and the hosted LLM quota is small.
    """
    run = await _open_run(session, actor, source_ids, mode)
    run_id = str(run.id)
    pipeline_events.publish(run_id, "queued", {"trace_id": run.trace_id, "requested_mode": mode})

    if session_factory is None:
        session_factory = background_session_factory()

    task = asyncio.create_task(
        _run_in_background(
            run.id, actor, source_ids=source_ids, mode=mode, session_factory=session_factory
        ),
        name=f"pipeline-{run_id}",
    )
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return agent_run_out(run)


async def _run_in_background(
    run_uuid: uuid.UUID,
    actor: UserContext,
    *,
    source_ids: list[uuid.UUID] | None,
    mode: str,
    session_factory: Callable[[], Any],
) -> None:
    run_id = str(run_uuid)
    sink = _bus_sink(run_id)
    run: AgentRun | None = None
    try:
        async with session_factory() as session:
            run = await session.get(AgentRun, run_uuid)
            if run is None:
                raise LookupError("agent run row disappeared")
            try:
                await _execute(
                    session, actor, run, source_ids=source_ids, mode=mode, on_event=sink
                )
                await session.commit()
            except Exception:
                # Discard partial pipeline writes, then record the failure in
                # a fresh transaction (status, error and an audit event).
                error = run.error
                await session.rollback()
                await _mark_failed(session_factory, run_uuid, actor, error)
                raise
    except Exception as exc:  # noqa: BLE001 - reported through the event stream
        logger.exception("background pipeline run %s failed", run_id)
        if run_id not in pipeline_events.active_run_ids():
            return
        pipeline_events.publish(
            run_id, "error", {"message": "Pipeline failed.", "error": type(exc).__name__}
        )
        payload: dict[str, Any] = {
            "status": "failed",
            "message": "Pipeline failed.",
            "counts": {},
            "created_risk_ids": [],
            "error_count": 1,
            "errors": [],
            "trace_id": run.trace_id if run is not None else None,
        }
        pipeline_events.publish(run_id, "done", payload)
        return
    if run is not None and run_id in pipeline_events.active_run_ids():
        pipeline_events.publish(run_id, "done", done_payload(run))
    # Same post-run Neo4j projection refresh as the synchronous endpoint; it
    # is a no-op unless NEO4J_ENABLED and GRAPH_SYNC_AFTER_PIPELINE are set,
    # and it never raises.
    from app.graph.neo4j_sync import refresh_projection_in_background

    await refresh_projection_in_background()


async def _mark_failed(
    session_factory: Callable[[], Any],
    run_uuid: uuid.UUID,
    actor: UserContext,
    error: str | None,
) -> None:
    try:
        async with session_factory() as session:
            row = await session.get(AgentRun, run_uuid)
            if row is None:
                return
            row.status = "failed"
            row.error = error or "Pipeline failed"
            row.finished_at = datetime.now(UTC)
            await record_audit(
                session,
                actor=actor,
                action="pipeline.failed",
                entity_type="agent_run",
                entity_id=str(row.id),
                payload={"trace_id": row.trace_id, "error": row.error, "demo": True},
            )
            await session.commit()
    except Exception:  # noqa: BLE001 - best effort; the stream still reports failure
        logger.exception("could not record failure for pipeline run %s", run_uuid)


async def get_pipeline_run(session: AsyncSession, run_id: uuid.UUID) -> AgentRun | None:
    return await session.get(AgentRun, run_id)


async def list_pipeline_runs(session: AsyncSession, limit: int = 20) -> list[AgentRunOut]:
    runs = list(
        (
            await session.execute(
                select(AgentRun).order_by(AgentRun.started_at.desc()).limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return [agent_run_out(run) for run in runs]
