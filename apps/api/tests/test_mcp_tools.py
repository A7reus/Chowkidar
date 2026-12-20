from __future__ import annotations

import asyncio

import pytest
from app.mcp import evidence_server, server
from app.mcp.server import api, mcp


def test_mcp_exposes_read_only_risk_tools() -> None:
    names = asyncio.run(_tool_names())
    assert names == {
        "dashboard_summary",
        "list_open_risks",
        "get_risk",
        "list_pending_approvals",
        "supply_chain_graph",
    }


def test_mcp_exposes_review_prompt_and_methodology() -> None:
    prompts = asyncio.run(mcp.list_prompts())
    resources = asyncio.run(mcp.list_resources())
    assert [prompt.name for prompt in prompts] == ["risk_review_prompt"]
    assert [str(resource.uri) for resource in resources] == ["chowkidar://methodology"]


async def _tool_names() -> set[str]:
    try:
        tools = await mcp.list_tools()
        return {tool.name for tool in tools}
    finally:
        await api.close()


def test_mcp_cli_defaults_to_stdio(monkeypatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(mcp, "run", lambda **kwargs: calls.append(kwargs))
    server.main([])
    assert calls == [{}]


def test_mcp_cli_serves_streamable_http_with_bearer_token(monkeypatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(mcp, "run", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setattr(mcp, "auth", None)
    monkeypatch.setenv("CHOWKIDAR_MCP_HTTP_TOKEN", "test-token")
    server.main(["--transport", "http", "--port", "9999"])
    assert calls == [{"transport": "http", "host": "127.0.0.1", "port": 9999}]
    assert mcp.auth is not None


def test_mcp_http_fails_closed_without_a_token(monkeypatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(mcp, "run", lambda **kwargs: calls.append(kwargs))
    monkeypatch.delenv("CHOWKIDAR_MCP_HTTP_TOKEN", raising=False)
    with pytest.raises(SystemExit):
        server.main(["--transport", "http"])
    assert calls == []


def test_mcp_http_allows_explicit_loopback_unauthenticated_mode(monkeypatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(mcp, "run", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setattr(mcp, "auth", object())
    monkeypatch.delenv("CHOWKIDAR_MCP_HTTP_TOKEN", raising=False)
    server.main(["--transport", "http", "--allow-unauthenticated"])
    assert calls == [{"transport": "http", "host": "127.0.0.1", "port": 8765}]
    assert mcp.auth is None


def test_mcp_http_rejects_unauthenticated_non_loopback_host(monkeypatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(mcp, "run", lambda **kwargs: calls.append(kwargs))
    monkeypatch.delenv("CHOWKIDAR_MCP_HTTP_TOKEN", raising=False)
    with pytest.raises(SystemExit):
        server.main(
            [
                "--transport",
                "http",
                "--allow-unauthenticated",
                "--host",
                "0.0.0.0",  # noqa: S104 - asserting that a non-loopback bind is rejected
            ]
        )
    assert calls == []


def test_evidence_server_exposes_read_only_tools() -> None:
    async def _names() -> set[str]:
        try:
            tools = await evidence_server.mcp.list_tools()
            return {tool.name for tool in tools}
        finally:
            await api.close()

    assert asyncio.run(_names()) == {
        "search_evidence",
        "search_evidence_with_graph",
        "verify_citation",
        "get_regulatory_source",
        "list_active_obligations",
    }


def test_evidence_server_exposes_prompt_and_resource() -> None:
    prompts = asyncio.run(evidence_server.mcp.list_prompts())
    resources = asyncio.run(evidence_server.mcp.list_resources())
    assert [prompt.name for prompt in prompts] == ["citation_audit_prompt"]
    assert [str(resource.uri) for resource in resources] == [
        "chowkidar://regulatory-streams"
    ]


def test_evidence_cli_defaults_to_port_8766(monkeypatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(evidence_server.mcp, "run", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setattr(evidence_server.mcp, "auth", None)
    monkeypatch.setenv("CHOWKIDAR_MCP_HTTP_TOKEN", "test-token")
    evidence_server.main(["--transport", "http"])
    assert calls == [{"transport": "http", "host": "127.0.0.1", "port": 8766}]


def test_mcp_http_rejects_token_with_allow_unauthenticated(monkeypatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(mcp, "run", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setenv("CHOWKIDAR_MCP_HTTP_TOKEN", "test-token")
    with pytest.raises(SystemExit):
        server.main(["--transport", "http", "--allow-unauthenticated"])
    assert calls == []


@pytest.mark.parametrize("risk_id", ["../evals/summary?x=1", "not-a-uuid", ""])
def test_get_risk_refuses_ids_that_are_not_uuids(monkeypatch, risk_id: str) -> None:
    async def must_not_call(*_args, **_kwargs):
        raise AssertionError("no request should be sent for an invalid id")

    monkeypatch.setattr(api, "get", must_not_call)
    with pytest.raises(ValueError, match="risk UUID"):
        asyncio.run(server.get_risk(risk_id))


def test_get_risk_requests_the_canonical_uuid_path(monkeypatch) -> None:
    seen: list[str] = []

    async def fake_get(path: str, **_kwargs):
        seen.append(path)
        return {}

    monkeypatch.setattr(api, "get", fake_get)
    asyncio.run(server.get_risk(" 00000000-0000-0000-0000-000000000ABC "))
    assert seen == ["/api/v1/risks/00000000-0000-0000-0000-000000000abc"]
