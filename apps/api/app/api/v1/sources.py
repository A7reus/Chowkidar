from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select

from app.api.deps import AnalystUser, CurrentUser, SessionDep
from app.api.v1.uploads import form_bool, multipart_openapi, read_upload
from app.core.config import get_settings
from app.core.ratelimit import rate_limit
from app.db.models import Source
from app.schemas import DocumentUploadResponse, SourceOut, SourceSyncResponse
from app.services.document_upload import DocumentUploadError, ingest_document
from app.services.pipeline import PipelineAlreadyRunning, run_pipeline
from app.services.sources import list_sources, sync_source

router = APIRouter(prefix="/sources", tags=["sources"])


@router.get("", response_model=list[SourceOut])
async def get_sources(session: SessionDep, _user: CurrentUser) -> list[SourceOut]:
    return await list_sources(session)


@router.post(
    "/{source_id}/sync",
    response_model=SourceSyncResponse,
    dependencies=[Depends(rate_limit("source-sync", "mutation"))],
)
async def sync(
    source_id: uuid.UUID,
    session: SessionDep,
    user: AnalystUser,
) -> SourceSyncResponse:
    source = (
        await session.execute(select(Source).where(Source.id == source_id))
    ).scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    if source.connector_key == "upload":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Uploaded documents are added through the upload endpoint, not synced.",
        )
    result = await sync_source(session, source, user)
    await session.commit()
    if result.mode == "live_failed":
        # The failed run and its audit entry are persisted before returning an
        # error, so the UI never shows a stale healthy state after a failure.
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=result.message,
        )
    return result


@router.post(
    "/uploads",
    response_model=DocumentUploadResponse,
    dependencies=[Depends(rate_limit("document-upload", "mutation"))],
    openapi_extra=multipart_openapi(
        {
            "file": {
                "type": "string",
                "format": "binary",
                "description": "PDF, TXT, Markdown or HTML",
            },
            "title": {"type": "string"},
            "jurisdiction": {"type": "string", "default": "GLOBAL"},
            "run_pipeline": {"type": "boolean", "default": False},
            "pipeline_mode": {"type": "string", "enum": ["mock", "live"], "default": "mock"},
        },
        ["file"],
    ),
)
async def upload_document(
    request: Request,
    session: SessionDep,
    user: AnalystUser,
) -> DocumentUploadResponse:
    """Turn an uploaded document into a signal with evidence chunks.

    The same bytes (by SHA-256) never create a second signal. With
    ``run_pipeline=true`` the agent pipeline runs for this one signal; a
    pipeline failure is reported but does not undo the upload.
    """
    settings = get_settings()
    filename, data, declared, fields = await read_upload(
        request, max_bytes=settings.document_upload_max_bytes
    )
    try:
        result = await ingest_document(
            session,
            user,
            filename=filename,
            data=data,
            declared_content_type=declared,
            title=fields.get("title"),
            jurisdiction=fields.get("jurisdiction"),
            max_bytes=settings.document_upload_max_bytes,
            max_pages=settings.document_upload_max_pages,
            max_chars=settings.document_upload_max_chars,
        )
    except DocumentUploadError as exc:
        await session.rollback()
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    await session.commit()

    signal = result.signal
    upload_meta = (signal.extra or {}).get("upload", {})
    response = DocumentUploadResponse(
        duplicate=result.duplicate,
        signal_id=signal.id,
        source_id=result.source.id,
        title=signal.title,
        filename=result.filename,
        sha256=result.sha256,
        size_bytes=result.size_bytes,
        content_type=str(upload_meta.get("content_type") or ""),
        parser=str(upload_meta.get("parser") or ""),
        pages=upload_meta.get("pages"),
        chars=len(signal.raw_text),
        truncated=bool(upload_meta.get("truncated")),
        chunks=result.chunks,
        message=(
            "This file was already uploaded; the existing signal was reused."
            if result.duplicate
            else f"Created a signal with {result.chunks} evidence chunk(s)."
        ),
    )
    if form_bool(fields.get("run_pipeline")):
        mode = "live" if fields.get("pipeline_mode") == "live" else "mock"
        try:
            response.pipeline = await run_pipeline(
                session, user, source_ids=None, signal_ids=[signal.id], mode=mode
            )
            await session.commit()
        except PipelineAlreadyRunning:  # the upload is already committed
            response.pipeline_error = (
                "A pipeline run is already in progress; run the pipeline again when it finishes."
            )
        except Exception as exc:  # the upload is already committed
            await session.rollback()
            response.pipeline_error = f"Pipeline failed: {type(exc).__name__}"
    return response
