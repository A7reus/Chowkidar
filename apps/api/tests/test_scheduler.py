from __future__ import annotations

from types import SimpleNamespace

import pytest
from app.services import scheduler as scheduler_service


@pytest.mark.asyncio
@pytest.mark.parametrize("run_on_start", [False, True])
async def test_scheduler_arms_interval_job(
    monkeypatch: pytest.MonkeyPatch, run_on_start: bool
) -> None:
    async def noop_sync() -> dict[str, int]:
        return {"sources": 0, "signals": 0, "failed": 0}

    settings = SimpleNamespace(
        enable_scheduler=True,
        scheduler_interval_minutes=60,
        scheduler_run_on_start=run_on_start,
    )
    scheduler_service.shutdown_scheduler()
    monkeypatch.setattr(scheduler_service, "get_settings", lambda: settings)
    monkeypatch.setattr(scheduler_service, "run_scheduled_sync", noop_sync)

    scheduler_service.start_scheduler()
    try:
        scheduler = scheduler_service._scheduler
        assert scheduler is not None
        assert scheduler.running
        job = scheduler.get_job("source-sync")
        assert job is not None
        assert job.next_run_time is not None
        assert scheduler_service.scheduler_next_run_at() is not None
    finally:
        scheduler_service.shutdown_scheduler()


class _ExpiringSource:
    """Mimics an ORM row whose attributes raise once the session rolled back."""

    def __init__(self, session: _FakeSyncSession, source_id: str, stream_key: str) -> None:
        self._session = session
        self._stream_key = stream_key
        self.id = source_id
        self.loaded_at = session.rollbacks

    @property
    def stream_key(self) -> str:
        if self._session.rollbacks != self.loaded_at:
            raise RuntimeError("expired attribute accessed outside the greenlet")
        return self._stream_key


class _FakeSyncSession:
    def __init__(self, rows: list[tuple[str, str]]) -> None:
        self.rows = rows
        self.rollbacks = 0
        self.commits = 0

    async def __aenter__(self) -> _FakeSyncSession:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    async def execute(self, _statement: object) -> SimpleNamespace:
        return SimpleNamespace(all=lambda: list(self.rows))

    async def get(self, _model: object, source_id: str) -> _ExpiringSource:
        key = dict(self.rows)[source_id]
        return _ExpiringSource(self, source_id, key)

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


@pytest.mark.asyncio
async def test_one_failing_source_does_not_abort_the_scheduled_sync(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _FakeSyncSession([("a", "federal_register"), ("b", "gdelt"), ("c", "rss")])
    synced: list[str] = []

    async def fake_sync(_session: object, source: _ExpiringSource, _actor: object) -> object:
        if source.id == "a":
            raise RuntimeError("database hiccup")
        synced.append(source.stream_key)
        return SimpleNamespace(signals_created=2, mode="live")

    monkeypatch.setattr(
        scheduler_service,
        "get_settings",
        lambda: SimpleNamespace(live_connectors_enabled=True, data_mode="hybrid"),
    )
    monkeypatch.setattr(scheduler_service, "live_connector_keys", lambda: ["any"])
    monkeypatch.setattr(scheduler_service, "AsyncSessionLocal", lambda: session)
    monkeypatch.setattr(scheduler_service, "sync_source", fake_sync)

    totals = await scheduler_service.run_scheduled_sync()

    assert synced == ["gdelt", "rss"]
    assert totals == {"sources": 2, "signals": 4, "failed": 1}
    assert session.rollbacks == 1
