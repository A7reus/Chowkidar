from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import AnalystUser, CurrentUser, SessionDep
from app.core.config import get_settings
from app.core.ratelimit import rate_limit
from app.mcp.clients.fetch_client import (
    FetchMCPDisabledError,
    FetchMCPError,
    FetchMCPRefusedError,
    FetchMCPTimeoutError,
)
from app.schemas import SignalDetail, SignalEnrichmentOut, SignalListResponse
from app.services.signals import get_signal, list_signals
from app.services.source_enrichment import (
    SignalHasNoURLError,
    SignalNotFoundError,
    enrich_signal,
)

router = APIRouter(prefix="/signals", tags=["signals"])


@router.get("", response_model=SignalListResponse)
async def signals(
    session: SessionDep,
    _user: CurrentUser,
    source_id: uuid.UUID | None = None,
    jurisdiction: str | None = None,
    severity: str | None = None,
    signal_type: str | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    q: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SignalListResponse:
    items, total = await list_signals(
        session,
        source_id=source_id,
        jurisdiction=jurisdiction,
        severity=severity,
        signal_type=signal_type,
        status=status_filter,
        query=q,
        limit=limit,
        offset=offset,
    )
    return SignalListResponse(items=items, total=total)


@router.get("/{signal_id}", response_model=SignalDetail)
async def signal_detail(
    signal_id: uuid.UUID, session: SessionDep, _user: CurrentUser
) -> SignalDetail:
    signal = await get_signal(session, signal_id)
    if signal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Signal not found")
    return signal


@router.post(
    "/{signal_id}/enrich",
    response_model=SignalEnrichmentOut,
    dependencies=[Depends(rate_limit("signal-enrich", "mutation"))],
)
async def enrich(
    signal_id: uuid.UUID,
    session: SessionDep,
    user: AnalystUser,
) -> SignalEnrichmentOut:
    """Fetch the signal's source page through the third-party Fetch MCP server.

    Stores the page text under ``metadata.enrichment``; ``raw_text`` (the cited
    evidence) is never changed.
    """
    if not get_settings().mcp_fetch_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Fetch MCP enrichment is disabled; set MCP_FETCH_ENABLED=true to use it",
        )
    try:
        result = await enrich_signal(session, signal_id, user)
    except SignalNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Signal not found") from exc
    except SignalHasNoURLError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except FetchMCPDisabledError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except FetchMCPError as exc:
        # Persist the failure audit entry before returning the error.
        await session.commit()
        if isinstance(exc, FetchMCPRefusedError):
            code = status.HTTP_422_UNPROCESSABLE_CONTENT
        elif isinstance(exc, FetchMCPTimeoutError):
            code = status.HTTP_504_GATEWAY_TIMEOUT
        else:
            code = status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    await session.commit()
    return result
