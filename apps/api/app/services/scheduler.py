from __future__ import annotations

import logging
from datetime import UTC, datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select

from app.connectors import live_connector_keys
from app.core.config import get_settings
from app.db.models import Source
from app.db.session import AsyncSessionLocal
from app.services.sources import SYSTEM_ACTOR, sync_source

logger = logging.getLogger("chowkidar.scheduler")

_scheduler: AsyncIOScheduler | None = None


async def run_scheduled_sync() -> dict[str, int]:
    """Sync every source that has a registered connector.

    The same service path is used by the HTTP route, so scheduled and manual
    runs produce identical audit entries and source-mode labels.
    """
    settings = get_settings()
    if not settings.live_connectors_enabled:
        logger.info("scheduler skipped: DATA_MODE=%s", settings.data_mode)
        return {"sources": 0, "signals": 0, "failed": 0}

    keys = live_connector_keys()
    totals = {"sources": 0, "signals": 0, "failed": 0}
    async with AsyncSessionLocal() as session:
        # Work from plain ids: a rollback after one failed source expires every
        # loaded ORM object, and touching an expired attribute in an async
        # session raises instead of lazily reloading.
        targets = list(
            (
                await session.execute(
                    select(Source.id, Source.stream_key)
                    .where(Source.connector_key.in_(keys))
                    .order_by(Source.name)
                )
            ).all()
        )
        for source_id, stream_key in targets:
            try:
                source = await session.get(Source, source_id)
                if source is None:
                    continue
                result = await sync_source(session, source, SYSTEM_ACTOR)
                await session.commit()
                totals["sources"] += 1
                totals["signals"] += result.signals_created
                if result.mode == "live_failed":
                    totals["failed"] += 1
            except Exception:
                await session.rollback()
                totals["failed"] += 1
                logger.exception("scheduled sync failed for %s", stream_key)
    logger.info(
        "scheduled sync complete: sources=%s signals=%s failed=%s",
        totals["sources"],
        totals["signals"],
        totals["failed"],
    )
    return totals


def start_scheduler() -> None:
    global _scheduler
    settings = get_settings()
    if not settings.enable_scheduler:
        logger.info("scheduler disabled (ENABLE_SCHEDULER=false)")
        return
    if _scheduler is not None:
        return
    scheduler = AsyncIOScheduler(timezone="UTC")
    job = scheduler.add_job(
        run_scheduled_sync,
        trigger="interval",
        minutes=max(1, settings.scheduler_interval_minutes),
        id="source-sync",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    if settings.scheduler_run_on_start:
        # Arm the first run immediately; otherwise the interval trigger computes
        # the first run from now. Passing next_run_time=None explicitly would
        # leave the job paused, which is not the intended behavior.
        job.modify(next_run_time=datetime.now(UTC))
    scheduler.start()
    _scheduler = scheduler
    logger.info(
        "scheduler started: every %s minute(s), run_on_start=%s",
        settings.scheduler_interval_minutes,
        settings.scheduler_run_on_start,
    )


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is None:
        return
    _scheduler.shutdown(wait=False)
    _scheduler = None
    logger.info("scheduler stopped")


def scheduler_running() -> bool:
    return _scheduler is not None and _scheduler.running


def scheduler_next_run_at() -> str | None:
    """Return the armed job's next run time, or None when it is paused/absent."""
    if _scheduler is None or not _scheduler.running:
        return None
    job = _scheduler.get_job("source-sync")
    if job is None or job.next_run_time is None:
        return None
    return job.next_run_time.isoformat()
