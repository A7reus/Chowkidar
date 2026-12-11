from __future__ import annotations

from fastapi import APIRouter, Depends, Response

from app.core.ratelimit import rate_limit
from app.db.session import AsyncSessionLocal
from app.schemas import PublicStatus
from app.services.public_status import get_public_status

router = APIRouter(prefix="/public", tags=["public"])


def get_status_session_factory():
    return AsyncSessionLocal


@router.get(
    "/status",
    response_model=PublicStatus,
    dependencies=[Depends(rate_limit("public-status", "public"))],
)
async def public_status(
    response: Response,
    session_factory=Depends(get_status_session_factory),  # noqa: B008
) -> PublicStatus:
    """Read-only system status for the public /docs page. No login.

    Aggregates only (counts, modes, eval metrics, audit-chain validity, sync
    times). Cached in-process and rate-limited per client.
    """
    status = await get_public_status(session_factory)
    response.headers["Cache-Control"] = f"public, max-age={status.cache_seconds}"
    return status
