"""GET /api/v1/public/status: unauthenticated, cached, rate-limited aggregates."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from app.api.v1.public import get_status_session_factory
from app.core.config import get_settings
from app.core.ratelimit import limiter
from app.main import app
from app.schemas import PublicStatus
from app.services.public_status import status_cache

FORBIDDEN_KEYS = {"title", "supplier_name", "quote", "email", "actor_email", "last_error", "url"}


@pytest.fixture(autouse=True)
def _reset():
    status_cache.reset()
    limiter.reset()
    yield
    status_cache.reset()
    limiter.reset()
    app.dependency_overrides.pop(get_status_session_factory, None)


def _broken_factory(calls: list[int]):
    @asynccontextmanager
    async def factory():
        calls.append(1)
        raise ConnectionError("database down")
        yield  # pragma: no cover

    return factory


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in _keys(item)}
    if isinstance(value, list):
        return {key for item in value for key in _keys(item)}
    return set()


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_public_status_needs_no_login_and_degrades_without_database() -> None:
    calls: list[int] = []
    app.dependency_overrides[get_status_session_factory] = lambda: _broken_factory(calls)
    async with _client() as client:
        response = await client.get("/api/v1/public/status")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["database"] == "unavailable"
    assert body["counts"] is None
    assert body["modes"]["llm_mode"] == get_settings().llm_mode
    assert response.headers["cache-control"].startswith("public, max-age=")


async def test_public_status_is_cached_between_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "public_status_cache_seconds", 30)
    calls: list[int] = []
    app.dependency_overrides[get_status_session_factory] = lambda: _broken_factory(calls)
    async with _client() as client:
        first = await client.get("/api/v1/public/status")
        second = await client.get("/api/v1/public/status")
    assert first.json()["generated_at"] == second.json()["generated_at"]
    assert len(calls) == 1


async def test_public_status_is_rate_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "public_rate_limit_per_minute", 2)
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    app.dependency_overrides[get_status_session_factory] = lambda: _broken_factory([])
    async with _client() as client:
        codes = [(await client.get("/api/v1/public/status")).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_public_status_schema_has_no_sensitive_fields() -> None:
    schema = PublicStatus.model_json_schema()
    properties = set(schema["properties"])
    for definition in schema["$defs"].values():
        properties |= set(definition.get("properties", {}))
    assert "counts" in properties and "risks_by_priority" in properties
    assert not FORBIDDEN_KEYS & properties


async def test_public_status_is_in_openapi_without_security() -> None:
    async with _client() as client:
        spec = (await client.get("/openapi.json")).json()
    operation = spec["paths"]["/api/v1/public/status"]["get"]
    assert "security" not in operation
    for path in (
        "/api/v1/pipeline/runs",
        "/api/v1/pipeline/runs/{run_id}",
        "/api/v1/pipeline/runs/{run_id}/events",
    ):
        assert path in spec["paths"], path
