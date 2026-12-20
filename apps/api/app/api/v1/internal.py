"""Machine-to-machine routes for automation (n8n, cron, CI).

Disabled (404) until ``INTERNAL_API_KEY`` is set. Callers authenticate with
``X-Internal-Key``, which is compared in constant time. Sources are addressed by
their stable slug (``stream_key``), not by database UUID, so a workflow keeps
working after a reseed. Every call runs through the same services as the
analyst routes and is audited with the ``automation`` actor.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from app.api.deps import SessionDep, require_internal_key
from app.connectors import get_connector
from app.core.auth import Role, UserContext
from app.core.ratelimit import rate_limit
from app.db.models import Source
from app.schemas import (
    InternalPipelineRunRequest,
    InternalSourceOut,
    PipelineRunResponse,
    SourceSyncResponse,
)
from app.services.pipeline import PipelineAlreadyRunning, run_pipeline
from app.services.sources import sync_source

AUTOMATION_ACTOR = UserContext(
    id="automation",
    email="automation@chowkidar.local",
    name="automation",
    role=Role.ANALYST,
    is_demo=False,
)

router = APIRouter(
    prefix="/internal",
    tags=["internal"],
    # The limiter runs first so failed key attempts are counted too; route-level
    # limits would only run after the key check had already passed.
    dependencies=[Depends(rate_limit("internal-key", "mutation")), Depends(require_internal_key)],
)


@router.get(
    "/sources",
    response_model=list[InternalSourceOut],
    dependencies=[Depends(rate_limit("internal-read", "mutation"))],
)
async def internal_sources(
    session: SessionDep,
    live_only: bool = False,
) -> list[InternalSourceOut]:
    sources = list((await session.execute(select(Source).order_by(Source.name))).scalars().all())
    items = [
        InternalSourceOut(
            slug=source.stream_key,
            name=source.name,
            connector=source.connector_key,
            live_capable=get_connector(source.connector_key) is not None,
            status=source.status,
            last_sync_mode=source.last_sync_mode,
            last_synced_at=source.last_synced_at,
        )
        for source in sources
    ]
    return [item for item in items if item.live_capable] if live_only else items


@router.post(
    "/sources/{slug}/sync",
    response_model=SourceSyncResponse,
    dependencies=[Depends(rate_limit("internal-sync", "mutation"))],
)
async def internal_sync(slug: str, session: SessionDep) -> SourceSyncResponse:
    source = (
        await session.execute(select(Source).where(Source.stream_key == slug))
    ).scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    if source.connector_key == "upload":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Uploaded documents are added through the upload endpoint, not synced.",
        )
    result = await sync_source(session, source, AUTOMATION_ACTOR)
    await session.commit()
    if result.mode == "live_failed":
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=result.message)
    return result


@router.post(
    "/pipeline/run",
    response_model=PipelineRunResponse,
    dependencies=[Depends(rate_limit("internal-pipeline", "mutation"))],
)
async def internal_pipeline_run(
    session: SessionDep,
    payload: InternalPipelineRunRequest | None = None,
) -> PipelineRunResponse:
    payload = payload or InternalPipelineRunRequest()
    source_ids = None
    if payload.source_slugs:
        rows = (
            await session.execute(
                select(Source.id, Source.stream_key).where(
                    Source.stream_key.in_(payload.source_slugs)
                )
            )
        ).all()
        found = {row.stream_key for row in rows}
        missing = sorted(set(payload.source_slugs) - found)
        if missing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Unknown source slug(s): {', '.join(missing)}",
            )
        source_ids = [row.id for row in rows]
    try:
        result = await run_pipeline(
            session, AUTOMATION_ACTOR, source_ids=source_ids, mode=payload.mode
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
    return result
