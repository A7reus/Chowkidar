from __future__ import annotations

import sys
import types
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from app.api.v1 import internal
from app.core.config import get_settings
from app.core.ratelimit import limiter
from app.db.session import get_session
from app.main import app
from app.schemas import AgentRunOut, PipelineRunResponse, SourceOut, SourceSyncResponse

KEY = "test-internal-key-7b1d0c5e9f2a4c68"


@pytest.fixture(autouse=True)
def _no_litellm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "litellm", types.SimpleNamespace())


class _Result:
    def __init__(self, value: Any) -> None:
        self.value = value

    def scalar_one_or_none(self) -> Any:
        return self.value

    def scalars(self) -> _Result:
        return self

    def all(self) -> Any:
        return self.value


class _Session:
    def __init__(self, value: Any = None) -> None:
        self.value = value
        self.commits = 0

    async def execute(self, *_: Any, **__: Any) -> _Result:
        return _Result(self.value)

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        return None


def _source(slug: str = "us_federal_register", connector: str = "federal_register") -> Any:
    return SimpleNamespace(
        id=uuid.uuid4(),
        name="US Federal Register",
        stream_key=slug,
        source_type="regulatory",
        jurisdiction="US",
        url="https://www.federalregister.gov",
        cadence="daily",
        status="healthy",
        connector_key=connector,
        last_sync_mode=None,
        last_signal_count=0,
        last_synced_at=None,
        last_error=None,
    )


@pytest.fixture
def session_value(monkeypatch: pytest.MonkeyPatch) -> Any:
    holder: dict[str, Any] = {"session": _Session()}

    async def override() -> AsyncIterator[_Session]:
        yield holder["session"]

    app.dependency_overrides[get_session] = override
    limiter.reset()
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    yield holder
    app.dependency_overrides.pop(get_session, None)
    limiter.reset()


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.parametrize("key", ["", "change-me-internal", "replace-with-a-random-internal-key"])
async def test_internal_routes_404_when_key_unset_or_placeholder(
    monkeypatch: pytest.MonkeyPatch, session_value: Any, key: str
) -> None:
    monkeypatch.setattr(get_settings(), "internal_api_key", key)
    async with _client() as client:
        for method, path in (
            ("GET", "/api/v1/internal/sources"),
            ("POST", "/api/v1/internal/sources/bd_bank/sync"),
            ("POST", "/api/v1/internal/pipeline/run"),
        ):
            response = await client.request(method, path, headers={"X-Internal-Key": key or "x"})
            assert response.status_code == 404, path


async def test_internal_routes_reject_missing_or_wrong_key(
    monkeypatch: pytest.MonkeyPatch, session_value: Any
) -> None:
    monkeypatch.setattr(get_settings(), "internal_api_key", KEY)
    async with _client() as client:
        missing = await client.post("/api/v1/internal/sources/bd_bank/sync")
        wrong = await client.post(
            "/api/v1/internal/sources/bd_bank/sync", headers={"X-Internal-Key": KEY + "x"}
        )
        bearer_only = await client.post(
            "/api/v1/internal/sources/bd_bank/sync", headers={"X-Demo-Role": "admin"}
        )
    assert missing.status_code == wrong.status_code == bearer_only.status_code == 401


def test_internal_key_is_compared_in_constant_time(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api import deps

    calls: list[tuple[bytes, bytes]] = []
    real = deps.hmac.compare_digest

    def spy(a: bytes, b: bytes) -> bool:
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(get_settings(), "internal_api_key", KEY)
    monkeypatch.setattr(deps.hmac, "compare_digest", spy)
    assert deps.require_internal_key(KEY) is True
    assert calls == [(KEY.encode(), KEY.encode())]


async def test_sync_by_slug_uses_automation_actor_and_commits(
    monkeypatch: pytest.MonkeyPatch, session_value: Any
) -> None:
    monkeypatch.setattr(get_settings(), "internal_api_key", KEY)
    source = _source()
    session_value["session"] = _Session(source)
    seen: dict[str, Any] = {}

    async def fake_sync(session: Any, src: Any, actor: Any) -> SourceSyncResponse:
        seen["source"], seen["actor"] = src, actor
        return SourceSyncResponse(
            source=SourceOut.model_validate(src, from_attributes=True),
            signals_created=3,
            message="Synced",
            mode="live",
            connector=src.connector_key,
        )

    monkeypatch.setattr(internal, "sync_source", fake_sync)
    async with _client() as client:
        response = await client.post(
            "/api/v1/internal/sources/us_federal_register/sync", headers={"X-Internal-Key": KEY}
        )
    assert response.status_code == 200, response.text
    assert response.json()["signals_created"] == 3
    assert seen["source"] is source
    assert seen["actor"].id == "automation" and seen["actor"].name == "automation"
    assert session_value["session"].commits == 1


async def test_sync_unknown_slug_is_404(
    monkeypatch: pytest.MonkeyPatch, session_value: Any
) -> None:
    monkeypatch.setattr(get_settings(), "internal_api_key", KEY)
    async with _client() as client:
        response = await client.post(
            "/api/v1/internal/sources/nope/sync", headers={"X-Internal-Key": KEY}
        )
    assert response.status_code == 404
    assert response.json()["detail"] == "Source not found"


async def test_list_sources_exposes_slugs(
    monkeypatch: pytest.MonkeyPatch, session_value: Any
) -> None:
    monkeypatch.setattr(get_settings(), "internal_api_key", KEY)
    session_value["session"] = _Session(
        [_source(), _source("legacy_fixture", connector="fixture")]
    )
    async with _client() as client:
        everything = await client.get("/api/v1/internal/sources", headers={"X-Internal-Key": KEY})
        live = await client.get(
            "/api/v1/internal/sources?live_only=true", headers={"X-Internal-Key": KEY}
        )
    assert [s["slug"] for s in everything.json()] == ["us_federal_register", "legacy_fixture"]
    assert [s["slug"] for s in live.json()] == ["us_federal_register"]


async def test_pipeline_run_uses_automation_actor(
    monkeypatch: pytest.MonkeyPatch, session_value: Any
) -> None:
    monkeypatch.setattr(get_settings(), "internal_api_key", KEY)
    seen: dict[str, Any] = {}

    async def fake_run(session: Any, actor: Any, *, source_ids: Any, mode: str) -> Any:
        seen.update(actor=actor, source_ids=source_ids, mode=mode)
        now = datetime.now(UTC)
        return PipelineRunResponse(
            run=AgentRunOut(
                id=uuid.uuid4(),
                workflow="w",
                status="completed",
                input={},
                output={},
                error=None,
                started_at=now,
                finished_at=now,
                trace_id="run-abc",
            ),
            message="Created 1 cited risk(s)",
            counts={"risks": 1},
            created_risk_ids=[],
            errors=[],
        )

    monkeypatch.setattr(internal, "run_pipeline", fake_run)
    async with _client() as client:
        no_body = await client.post(
            "/api/v1/internal/pipeline/run", headers={"X-Internal-Key": KEY}
        )
        with_body = await client.post(
            "/api/v1/internal/pipeline/run",
            headers={"X-Internal-Key": KEY},
            json={"mode": "mock"},
        )
    assert no_body.status_code == 200, no_body.text
    assert with_body.status_code == 200
    assert seen["actor"].id == "automation"
    assert seen["mode"] == "mock" and seen["source_ids"] is None
    assert session_value["session"].commits == 2


async def test_internal_routes_are_rate_limited(
    monkeypatch: pytest.MonkeyPatch, session_value: Any
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "internal_api_key", KEY)
    monkeypatch.setattr(settings, "mutation_rate_limit_per_minute", 2)
    async with _client() as client:
        codes = [
            (
                await client.post(
                    "/api/v1/internal/sources/nope/sync", headers={"X-Internal-Key": KEY}
                )
            ).status_code
            for _ in range(3)
        ]
    assert codes == [404, 404, 429]


async def test_openapi_lists_internal_and_webhook_routes() -> None:
    async with _client() as client:
        paths = (await client.get("/openapi.json")).json()["paths"]
    for path in (
        "/api/v1/internal/sources",
        "/api/v1/internal/sources/{slug}/sync",
        "/api/v1/internal/pipeline/run",
        "/api/v1/webhooks/test",
        "/api/v1/webhooks/status",
    ):
        assert path in paths, path


async def test_wrong_key_attempts_are_rate_limited(
    monkeypatch: pytest.MonkeyPatch, session_value: Any
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "internal_api_key", KEY)
    monkeypatch.setattr(settings, "mutation_rate_limit_per_minute", 2)
    async with _client() as client:
        codes = [
            (
                await client.post(
                    "/api/v1/internal/sources/nope/sync", headers={"X-Internal-Key": "guess"}
                )
            ).status_code
            for _ in range(3)
        ]
    assert codes == [401, 401, 429]


async def test_uploads_source_cannot_be_synced(
    monkeypatch: pytest.MonkeyPatch, session_value: Any
) -> None:
    monkeypatch.setattr(get_settings(), "internal_api_key", KEY)
    session_value["session"] = _Session(_source("uploads", "upload"))

    async def must_not_sync(*_args: Any) -> None:
        raise AssertionError("the uploads source must not be synced")

    monkeypatch.setattr(internal, "sync_source", must_not_sync)
    async with _client() as client:
        response = await client.post(
            "/api/v1/internal/sources/uploads/sync", headers={"X-Internal-Key": KEY}
        )
    assert response.status_code == 409
