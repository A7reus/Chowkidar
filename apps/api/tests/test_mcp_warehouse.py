from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from app.mcp import warehouse_server
from app.mcp.server import api

mcp = warehouse_server.mcp


def test_warehouse_server_exposes_read_only_tools() -> None:
    async def _names() -> set[str]:
        try:
            return {tool.name for tool in await mcp.list_tools()}
        finally:
            await api.close()

    assert asyncio.run(_names()) == {
        "warehouse_status",
        "risk_distribution",
        "supplier_exposure",
        "audit_integrity",
        "signal_anomalies",
        "risk_score_statistics",
    }


def test_warehouse_server_exposes_prompt_and_resource() -> None:
    prompts = asyncio.run(mcp.list_prompts())
    resources = asyncio.run(mcp.list_resources())
    assert [prompt.name for prompt in prompts] == ["anomaly_briefing_prompt"]
    assert [str(resource.uri) for resource in resources] == [
        "chowkidar://warehouse-methods"
    ]


def test_methods_resource_quotes_the_live_thresholds() -> None:
    text = warehouse_server.warehouse_methods()
    assert "Poisson" in text
    assert "|z| >= 3" in text
    assert "not legal conclusions" in text


def _structured(result: Any) -> dict[str, Any]:
    if getattr(result, "structured_content", None):
        return result.structured_content
    return json.loads(result.content[0].text)


def test_tools_only_issue_get_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, Any]] = []

    async def fake_get(path: str, params: dict[str, Any] | None = None) -> Any:
        calls.append((path, params))
        if path.endswith("/insights"):
            return {
                "signal_volume": {
                    "as_of": "2026-11-30",
                    "lookback_days": 90,
                    "baseline_window_days": 14,
                    "anomalies": [{"source": "GDELT", "observed": 40}],
                    "sources": [],
                },
                "thresholds": {"z_score_threshold": 3.0, "poisson_tail_alpha": 0.001},
                "score_distribution": {"count": 8},
                "concentration": {"band": "high"},
                "heatmap": [],
            }
        return {
            "view": "audit_integrity",
            "columns": ["actor_email", "broken_links"],
            "rows": [{"actor_email": "a", "broken_links": 0}, {"actor_email": "b", "broken_links": 2}],
            "row_count": 2,
            "truncated": False,
        }

    monkeypatch.setattr(api, "get", fake_get)

    async def _run() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        anomalies = _structured(
            await mcp.call_tool("signal_anomalies", {"as_of": "2026-11-30"})
        )
        audit = _structured(await mcp.call_tool("audit_integrity", {"limit": 1}))
        stats = _structured(await mcp.call_tool("risk_score_statistics", {}))
        return anomalies, audit, stats

    anomalies, audit, stats = asyncio.run(_run())
    assert anomalies["anomalies"] == [{"source": "GDELT", "observed": 40}]
    assert anomalies["thresholds"]["z_score_threshold"] == 3.0
    assert audit["rows"] == [{"actor_email": "a", "broken_links": 0}]
    assert audit["truncated"] is True
    assert stats["concentration"] == {"band": "high"}
    assert calls[0] == ("/api/v1/warehouse/insights", {"as_of": "2026-11-30"})
    assert calls[1] == ("/api/v1/warehouse/views/audit_integrity", None)


def test_warehouse_cli_defaults_to_stdio(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(mcp, "run", lambda **kwargs: calls.append(kwargs))
    warehouse_server.main([])
    assert calls == [{}]


def test_warehouse_cli_serves_http_on_8767_with_token(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(mcp, "run", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setattr(mcp, "auth", None)
    monkeypatch.setenv("CHOWKIDAR_MCP_HTTP_TOKEN", "test-token")
    warehouse_server.main(["--transport", "http"])
    assert calls == [{"transport": "http", "host": "127.0.0.1", "port": 8767}]
    assert mcp.auth is not None


def test_warehouse_http_fails_closed_without_token(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(mcp, "run", lambda **kwargs: calls.append(kwargs))
    monkeypatch.delenv("CHOWKIDAR_MCP_HTTP_TOKEN", raising=False)
    with pytest.raises(SystemExit):
        warehouse_server.main(["--transport", "sse"])
    assert calls == []


def test_warehouse_http_unauthenticated_is_loopback_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(mcp, "run", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setattr(mcp, "auth", object())
    monkeypatch.delenv("CHOWKIDAR_MCP_HTTP_TOKEN", raising=False)
    warehouse_server.main(["--transport", "http", "--allow-unauthenticated"])
    assert calls == [{"transport": "http", "host": "127.0.0.1", "port": 8767}]
    assert mcp.auth is None
    with pytest.raises(SystemExit):
        warehouse_server.main(
            [
                "--transport",
                "http",
                "--allow-unauthenticated",
                "--host",
                "0.0.0.0",  # noqa: S104 - asserting that a non-loopback bind is rejected
            ]
        )
    assert len(calls) == 1


def test_warehouse_http_rejects_token_with_allow_unauthenticated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(mcp, "run", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setenv("CHOWKIDAR_MCP_HTTP_TOKEN", "test-token")
    with pytest.raises(SystemExit):
        warehouse_server.main(["--transport", "http", "--allow-unauthenticated"])
    assert calls == []
