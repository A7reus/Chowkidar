from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    status,
)
from fastapi.responses import StreamingResponse

from app.agents.pipeline import pipeline_events
from app.api.deps import AnalystUser, SessionDep
from app.core.config import get_settings
from app.core.ratelimit import rate_limit
from app.graph.neo4j_sync import refresh_projection_in_background
from app.schemas import (
    AgentRunOut,
    PipelineRunRequest,
    PipelineRunResponse,
    PipelineRunStarted,
)
from app.services.pipeline import (
    PipelineAlreadyRunning,
    done_payload,
    get_pipeline_run,
    list_pipeline_runs,
    run_pipeline,
    start_pipeline_run,
)
from app.services.pipeline_stream import stream_events, stream_single, synthetic_event
from app.services.serializers import agent_run_out

router = APIRouter(prefix="/pipeline", tags=["pipeline"])

SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    # Ask reverse proxies (nginx-style) not to buffer the stream.
    "X-Accel-Buffering": "no",
}


@router.post(
    "/run",
    response_model=PipelineRunResponse,
    dependencies=[Depends(rate_limit("pipeline-run", "mutation"))],
)
async def run(
    payload: PipelineRunRequest,
    session: SessionDep,
    user: AnalystUser,
    background_tasks: BackgroundTasks,
) -> PipelineRunResponse:
    try:
        result = await run_pipeline(
            session,
            user,
            source_ids=payload.source_ids,
            mode=payload.mode,
        )
    except PipelineAlreadyRunning as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "A pipeline run is already in progress.", "run_id": exc.run_id},
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Pipeline failed: {type(exc).__name__}",
        ) from exc
    await session.commit()
    settings = get_settings()
    if settings.neo4j_enabled and settings.graph_sync_after_pipeline:
        # Runs after the response is sent, with its own session; failures are
        # logged and never affect the pipeline result.
        background_tasks.add_task(refresh_projection_in_background)
    return result


@router.post(
    "/runs",
    response_model=PipelineRunStarted,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(rate_limit("pipeline-run", "mutation"))],
)
async def start_run(
    payload: PipelineRunRequest,
    session: SessionDep,
    user: AnalystUser,
) -> PipelineRunStarted:
    """Start a run in the background and return its id at once.

    Follow progress at ``events_url`` (Server-Sent Events) or poll
    ``GET /pipeline/runs/{run_id}``.
    """
    try:
        started = await start_pipeline_run(
            session, user, source_ids=payload.source_ids, mode=payload.mode
        )
    except PipelineAlreadyRunning as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "A pipeline run is already in progress.", "run_id": exc.run_id},
        ) from exc
    return PipelineRunStarted(
        run=started,
        events_url=f"/api/v1/pipeline/runs/{started.id}/events",
    )


@router.get("/runs", response_model=list[AgentRunOut])
async def runs(session: SessionDep, _user: AnalystUser) -> list[AgentRunOut]:
    return await list_pipeline_runs(session)


@router.get("/runs/{run_id}", response_model=AgentRunOut)
async def get_run(run_id: uuid.UUID, session: SessionDep, _user: AnalystUser) -> AgentRunOut:
    row = await get_pipeline_run(session, run_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    return agent_run_out(row)


@router.get(
    "/runs/{run_id}/events",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Server-Sent Events: run_started, node_started, node_finished, "
            "node_failed, error, unavailable and a final done event.",
            "content": {"text/event-stream": {}},
        },
        404: {"description": "Run not found"},
    },
)
async def run_events(
    run_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    _user: AnalystUser,
    after: Annotated[int | None, Query(ge=0, description="Replay events after this seq")] = None,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    """Stream one run's node transitions as ``text/event-stream``.

    Events are replayed from the start (or after ``Last-Event-ID`` / ``after``)
    so a late subscriber sees the whole run. Same role check as running the
    pipeline. Events live in this API process only; see docs/API.md.
    """
    key = str(run_id)
    after_seq = after or 0
    if last_event_id and last_event_id.strip().isdigit():
        after_seq = max(after_seq, int(last_event_id.strip()))

    if pipeline_events.has(key):
        replay, queue = pipeline_events.subscribe(key, after_seq)
        body = stream_events(
            key,
            replay,
            queue,
            is_disconnected=request.is_disconnected,
            heartbeat_seconds=get_settings().pipeline_stream_heartbeat_seconds,
        )
        return StreamingResponse(body, media_type="text/event-stream", headers=SSE_HEADERS)

    row = await get_pipeline_run(session, run_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    if row.status == "running":
        # Started by another process, or before a restart: no live history
        # here. The client should poll GET /pipeline/runs/{run_id}.
        event = synthetic_event(
            key,
            "unavailable",
            {"status": row.status, "reason": "Live events for this run are not held here."},
        )
    else:
        event = synthetic_event(key, "done", {**done_payload(row), "source": "database"})
    return StreamingResponse(stream_single(event), media_type="text/event-stream", headers=SSE_HEADERS)
