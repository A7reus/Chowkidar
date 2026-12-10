"""Read-only MCP server for the Chowkidar DuckDB analytical warehouse.

Exposes the warehouse's OLAP views and statistical insights (signal-volume
anomalies, risk-score distribution, supplier concentration) to MCP hosts.
Every tool is a GET against the authenticated REST API; nothing here can run
ad-hoc SQL, export files, or change state.

    cd apps/api
    uv run python -m app.mcp.warehouse_server                     # stdio
    uv run python -m app.mcp.warehouse_server --transport http    # :8767/mcp

HTTP/SSE follows the same fail-closed rules as the other Chowkidar servers:
``CHOWKIDAR_MCP_HTTP_TOKEN`` is required, and ``--allow-unauthenticated`` is
loopback-only and cannot be combined with a token.
"""

from __future__ import annotations

import argparse
import os
from typing import Any

from fastmcp import FastMCP

from app.mcp.server import api
from app.services import insights

mcp = FastMCP(
    name="chowkidar-warehouse",
    instructions=(
        "Read-only tools over Chowkidar's DuckDB analytical warehouse: risk "
        "concentration by jurisdiction and supplier tier, supplier exposure, "
        "audit hash-chain integrity, signal-volume anomalies and risk-score "
        "statistics. Results are statistics over a snapshot of the operational "
        "database, not legal conclusions. Quote the numbers and thresholds a flag "
        "is based on; never present an anomaly as proof of wrongdoing."
    ),
    version="0.1.0",
)


async def _view(view: str, limit: int) -> dict[str, Any]:
    data = await api.get(f"/api/v1/warehouse/views/{view}")
    rows = data.get("rows", [])
    cap = max(1, min(limit, 200))
    return {
        "view": data.get("view"),
        "columns": data.get("columns", []),
        "row_count": data.get("row_count"),
        "rows": rows[:cap],
        "truncated": bool(data.get("truncated")) or len(rows) > cap,
        "synced_at": data.get("synced_at"),
    }


@mcp.tool
async def warehouse_status() -> dict[str, Any]:
    """Return the DuckDB engine version, warehouse tables, row counts and last snapshot time."""
    data = await api.get("/api/v1/warehouse/summary")
    return {
        "status": data.get("status"),
        "engine": data.get("engine"),
        "duckdb_version": data.get("duckdb_version"),
        "storage": data.get("storage"),
        "tables": data.get("tables", []),
        "total_rows": data.get("total_rows"),
        "presets": data.get("presets", []),
        "last_synced_at": data.get("last_synced_at"),
    }


@mcp.tool
async def risk_distribution(limit: int = 50) -> dict[str, Any]:
    """Risk counts, average and max score, share and severity rank per jurisdiction x supplier tier."""
    return await _view("risk_distribution", limit)


@mcp.tool
async def supplier_exposure(limit: int = 50) -> dict[str, Any]:
    """Open-risk count, total and max score, and signal volume per supplier, ranked by exposure."""
    return await _view("supplier_exposure", limit)


@mcp.tool
async def audit_integrity(limit: int = 50) -> dict[str, Any]:
    """Audit-ledger activity per actor and the number of broken SHA-256 hash-chain links."""
    result = await _view("audit_integrity", limit)
    result["broken_links_total"] = sum(
        int(row.get("broken_links") or 0) for row in result["rows"]
    )
    return result


@mcp.tool
async def signal_anomalies(as_of: str | None = None) -> dict[str, Any]:
    """Per-source daily signal-volume anomalies (z-score, or Poisson tail for sparse sources).

    ``as_of`` is an optional ISO date (YYYY-MM-DD); the default is today in UTC.
    Each anomaly carries the observed count, the baseline expectation, the
    statistic and the threshold it crossed, plus a plain-language explanation.
    An empty ``anomalies`` list is a valid result.
    """
    params = {"as_of": as_of} if as_of else None
    data = await api.get("/api/v1/warehouse/insights", params=params)
    volume = data.get("signal_volume") or {}
    thresholds = data.get("thresholds") or {}
    return {
        "as_of": volume.get("as_of"),
        "lookback_days": volume.get("lookback_days"),
        "baseline_window_days": volume.get("baseline_window_days"),
        "anomalies": volume.get("anomalies", []),
        "sources": volume.get("sources", []),
        "thresholds": {
            key: thresholds.get(key)
            for key in (
                "z_score_threshold",
                "poisson_tail_alpha",
                "small_count_mean_threshold",
                "min_baseline_days",
                "min_spike_count",
            )
        },
    }


@mcp.tool
async def risk_score_statistics() -> dict[str, Any]:
    """Risk-score mean, median, p90, IQR outliers and supplier concentration (HHI)."""
    data = await api.get("/api/v1/warehouse/insights")
    return {
        "score_distribution": data.get("score_distribution"),
        "concentration": data.get("concentration"),
        "heatmap": data.get("heatmap", []),
    }


@mcp.prompt
def anomaly_briefing_prompt(as_of: str = "") -> str:
    """Build a cautious prompt that turns warehouse statistics into a short briefing."""
    when = f" as of {as_of}" if as_of else ""
    return (
        f"Prepare a short monitoring briefing{when} using the chowkidar-warehouse "
        "tools. Call warehouse_status to confirm the snapshot time, then "
        "signal_anomalies and risk_score_statistics. For each anomaly, state the "
        "source, the day, the observed and expected counts, and the statistic and "
        "threshold that flagged it. If there are no anomalies, say so plainly. "
        "Mention any IQR score outliers and the supplier concentration band. Treat "
        "every flag as a prompt for human review, not a finding of non-compliance, "
        "and do not give legal advice."
    )


@mcp.resource("chowkidar://warehouse-methods")
def warehouse_methods() -> str:
    """Explain how the warehouse snapshot, views and statistical tests work."""
    t = insights.thresholds()
    return (
        "Chowkidar warehouse: an in-process DuckDB columnar snapshot of PostgreSQL "
        "(risks, signals, suppliers, audit events), refreshed on demand or after a TTL.\n"
        "Signal-volume anomalies: daily signals per source, compared with the "
        f"previous {t['baseline_window_days']:g} days (at least {t['min_baseline_days']:g}). "
        f"Baseline mean >= {t['small_count_mean_threshold']:g}: z-score with sample "
        f"standard deviation (floor {t['min_stdev']:g}), flagged at |z| >= "
        f"{t['z_score_threshold']:g}. Smaller baselines: exact Poisson tail with rate "
        f"(sum + {t['poisson_rate_pseudocount']:g}) / days, flagged at p <= "
        f"{t['poisson_tail_alpha']:g}. A spike needs at least {t['min_spike_count']:g} "
        "signals.\n"
        "Risk scores: mean, median, sample standard deviation, linear-interpolation "
        f"quartiles and p90; Tukey outliers beyond {t['iqr_outlier_k']:g} x IQR.\n"
        "Supplier concentration: Herfindahl-Hirschman index of open-risk score shares "
        f"(0-10,000); moderate from {t['hhi_moderate']:g}, high above {t['hhi_high']:g}.\n"
        "These are statistics for prioritizing human review, not legal conclusions."
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Chowkidar warehouse MCP server")
    parser.add_argument("--transport", choices=["stdio", "http", "sse"], default="stdio")
    parser.add_argument("--host", default=os.getenv("CHOWKIDAR_MCP_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port", type=int, default=int(os.getenv("CHOWKIDAR_MCP_WAREHOUSE_PORT", "8767"))
    )
    parser.add_argument(
        "--allow-unauthenticated",
        action="store_true",
        help="Allow HTTP/SSE without a bearer token; only for a loopback host",
    )
    args = parser.parse_args(argv)

    if args.transport == "stdio":
        mcp.run()
        return

    http_token = os.getenv("CHOWKIDAR_MCP_HTTP_TOKEN", "")
    if http_token and args.allow_unauthenticated:
        parser.error("--allow-unauthenticated cannot be combined with CHOWKIDAR_MCP_HTTP_TOKEN")
    if not http_token and not args.allow_unauthenticated:
        parser.error("CHOWKIDAR_MCP_HTTP_TOKEN is required for HTTP/SSE transports")
    if args.allow_unauthenticated and args.host not in {"127.0.0.1", "localhost", "::1"}:
        parser.error("--allow-unauthenticated is only allowed with a loopback --host")

    mcp.auth = None
    if http_token:
        from fastmcp.server.auth.providers.jwt import StaticTokenVerifier

        mcp.auth = StaticTokenVerifier(
            tokens={http_token: {"client_id": "chowkidar-mcp-http", "scopes": []}}
        )
    mcp.run(transport=args.transport, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
