"""API contract tests for supplier import, document upload and the upload source guard.

No database is used: the session dependency is replaced, and every case here
is decided before a query would run (auth, transport checks, size, sniffing).
"""

from __future__ import annotations

import sys
import types
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from app.core.config import get_settings
from app.core.ratelimit import limiter
from app.db.session import get_session
from app.main import app


class NoQuerySession:
    async def execute(self, *_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("this request must be rejected before any query")

    async def rollback(self) -> None:
        return None

    async def commit(self) -> None:
        raise AssertionError("nothing should be committed")


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    # Importing the real litellm loads the repo .env; nothing here needs it.
    monkeypatch.setitem(sys.modules, "litellm", types.SimpleNamespace())

    async def fake_session() -> AsyncIterator[NoQuerySession]:
        yield NoQuerySession()

    limiter.reset()
    app.dependency_overrides[get_session] = fake_session
    try:
        yield httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    finally:
        app.dependency_overrides.pop(get_session, None)
        limiter.reset()


ANALYST = {"X-Demo-Role": "analyst"}
VIEWER = {"X-Demo-Role": "viewer"}


@pytest.mark.asyncio
async def test_openapi_lists_bulk_endpoints(client: httpx.AsyncClient) -> None:
    async with client:
        paths = (await client.get("/openapi.json")).json()["paths"]
    assert "multipart/form-data" in paths["/api/v1/suppliers/import"]["post"]["requestBody"]["content"]
    assert "multipart/form-data" in paths["/api/v1/sources/uploads"]["post"]["requestBody"]["content"]
    assert "/api/v1/suppliers/import/template" in paths


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/v1/suppliers/import", "/api/v1/sources/uploads"])
async def test_viewer_is_forbidden(client: httpx.AsyncClient, path: str) -> None:
    async with client:
        response = await client.post(
            path, headers=VIEWER, files={"file": ("a.csv", b"name,country,tier\n")}
        )
    assert response.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/v1/suppliers/import", "/api/v1/sources/uploads"])
async def test_unauthenticated_is_rejected(client: httpx.AsyncClient, path: str) -> None:
    async with client:
        response = await client.post(path, files={"file": ("a.txt", b"x")})
    assert response.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/v1/suppliers/import", "/api/v1/sources/uploads"])
async def test_json_body_is_unsupported_media_type(client: httpx.AsyncClient, path: str) -> None:
    async with client:
        response = await client.post(path, headers=ANALYST, json={"file": "x"})
    assert response.status_code == 415


@pytest.mark.asyncio
async def test_missing_file_field(client: httpx.AsyncClient) -> None:
    async with client:
        response = await client.post(
            "/api/v1/sources/uploads", headers=ANALYST, data={"title": "x"}, files={"other": ("a", b"")}
        )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_oversized_upload_is_413(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "document_upload_max_bytes", 2048)
    monkeypatch.setattr(get_settings(), "supplier_import_max_bytes", 2048)
    async with client:
        upload = await client.post(
            "/api/v1/sources/uploads", headers=ANALYST, files={"file": ("a.txt", b"x" * 100_000)}
        )
        # Below the Content-Length pre-check but above the per-file cap.
        imported = await client.post(
            "/api/v1/suppliers/import", headers=ANALYST, files={"file": ("a.csv", b"x" * 4000)}
        )
    assert upload.status_code == 413
    assert imported.status_code == 413


@pytest.mark.asyncio
async def test_upload_without_content_length_is_411(client: httpx.AsyncClient) -> None:
    boundary = "chowkidar-test"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="a.txt"\r\n'
        "Content-Type: text/plain\r\n\r\n"
        "hello\r\n"
        f"--{boundary}--\r\n"
    ).encode()

    async def chunked() -> AsyncIterator[bytes]:
        yield body  # a streamed body is sent chunked, with no Content-Length

    async with client:
        response = await client.post(
            "/api/v1/sources/uploads",
            headers={**ANALYST, "content-type": f"multipart/form-data; boundary={boundary}"},
            content=chunked(),
        )
    assert response.status_code == 411


@pytest.mark.asyncio
async def test_disguised_file_is_415(client: httpx.AsyncClient) -> None:
    async with client:
        response = await client.post(
            "/api/v1/sources/uploads",
            headers=ANALYST,
            files={"file": ("report.pdf", b"\x89PNG\r\n\x1a\nnot a pdf", "application/pdf")},
        )
    assert response.status_code == 415
    assert "not a PDF" in response.json()["detail"]


@pytest.mark.asyncio
async def test_supplier_import_rejects_binary_before_querying(client: httpx.AsyncClient) -> None:
    async with client:
        response = await client.post(
            "/api/v1/suppliers/import",
            headers=ANALYST,
            files={"file": ("suppliers.csv", b"%PDF-1.7 \x00\x01")},
        )
    assert response.status_code == 422
    assert "Unsupported file" in response.json()["detail"]


@pytest.mark.asyncio
async def test_template_download(client: httpx.AsyncClient) -> None:
    async with client:
        response = await client.get("/api/v1/suppliers/import/template", headers=VIEWER)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    assert response.text.splitlines()[0].startswith("name,country,tier")
