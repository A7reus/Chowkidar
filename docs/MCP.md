# Chowkidar MCP servers

Chowkidar exposes **three dedicated read-only** [FastMCP](https://gofastmcp.com/) servers, all built by the team. They let another agent inspect the risk register, evidence, pending approvals, the supply-chain graph, and warehouse statistics without mutating state or bypassing human approval:

1. **`chowkidar-risk`** (`apps/api/app/mcp/server.py`, port 8765) — Operational risk posture, risk register, approval queue, and supply chain network graph.
2. **`chowkidar-evidence`** (`apps/api/app/mcp/evidence_server.py`, port 8766) — Hybrid evidence search, multi-hop Graph RAG traversal, verbatim citation verification, and regulatory stream health.
3. **`chowkidar-warehouse`** (`apps/api/app/mcp/warehouse_server.py`, port 8767) — DuckDB warehouse status, the OLAP views (risk distribution, supplier exposure, audit hash-chain integrity), signal-volume anomalies, and risk-score statistics. See [WAREHOUSE.md](WAREHOUSE.md).

**Transports:** stdio (default) and Streamable HTTP (`--transport http`, SSE also available)

**Depends on the REST API:** every tool calls the Chowkidar REST API at `CHOWKIDAR_API_URL` (default `http://127.0.0.1:8000`), so the API must be running before an MCP host starts a server. The servers hold no database connection of their own.

**Project registration:** the repository's [`.mcp.json`](../.mcp.json) registers all three servers plus the official Fetch server over stdio, so an MCP host opened at the repository root can load them (see [Using the servers from Claude Code](#using-the-servers-from-claude-code)).

**Auth:** demo token obtained automatically from the local API; optionally set `CHOWKIDAR_MCP_TOKEN`. Over HTTP/SSE, `CHOWKIDAR_MCP_HTTP_TOKEN` is **required by default**; `--allow-unauthenticated` is only accepted with a loopback host and cannot be combined with a token.

---

## Why read-only?

Material actions in Chowkidar are intentionally human-gated:

- recording an approval or rejection,
- creating or changing remediation actions,
- running the pipeline,
- generating reports.

Exposing those over MCP would create a second, unaudited control plane. The MCP server therefore only reads. Operators use the role-gated web app or REST API for mutations.

---

## Prerequisites

1. Start Postgres and seed the demo:

   ```bash
   make services-up
   make migrate
   make seed
   ```

2. Start the API:

   ```bash
   make api
   ```

3. Run an MCP server (or let an MCP host start it from `.mcp.json`):

   ```bash
   make mcp-risk        # or: make mcp-evidence, make mcp-warehouse
   # equivalent:
   cd apps/api && uv run python -m app.mcp.server
   ```

The server talks to `CHOWKIDAR_API_URL` (default `http://127.0.0.1:8000`) and logs in with `CHOWKIDAR_DEMO_ROLE` (default `analyst`).

---

## Using the servers from Claude Code

The project [`.mcp.json`](../.mcp.json) declares four stdio servers:
`chowkidar-risk`, `chowkidar-evidence`, `chowkidar-warehouse` (each
`uv run --directory apps/api python -m app.mcp.<module>`) and `fetch`
(`uvx mcp-server-fetch`). Claude Code reads it when started at the repository
root and asks once for approval of project servers.

**Verified (2026-12-11, against a local API on `:8000`):** Claude Code was used as
the MCP host for all four servers:

| Server | Tool called | Result |
|---|---|---|
| `chowkidar-risk` | `dashboard_summary` | Company posture, risk counts and source health |
| `chowkidar-evidence` | `search_evidence_with_graph` ("SinoFab UFLPA ownership") | Cited chunks plus a traversed subgraph of 14 nodes and 21 edges |
| `chowkidar-warehouse` | `warehouse_status` | DuckDB snapshot status |
| `fetch` | `fetch` | Fetched `https://ustr.gov/rss.xml`; refused a gov.uk search URL disallowed by robots.txt |

Other MCP hosts (Claude Desktop, Cursor and similar) should work with the
configuration below, but they have not been tried.

## Client configuration

Example for another stdio MCP host (not tried):

```json
{
  "mcpServers": {
    "chowkidar": {
      "command": "uv",
      "args": [
        "run",
        "--project",
        "/absolute/path/to/ai-builders-congress/apps/api",
        "python",
        "-m",
        "app.mcp.server"
      ],
      "env": {
        "CHOWKIDAR_API_URL": "http://127.0.0.1:8000",
        "CHOWKIDAR_DEMO_ROLE": "analyst"
      }
    }
  }
}
```

If your client launches from the repository root, use a project flag instead of an absolute path:

```json
{
  "command": "uv",
  "args": ["run", "--project", "apps/api", "python", "-m", "app.mcp.server"]
}
```

For a deployed API:

```json
{
  "env": {
    "CHOWKIDAR_API_URL": "https://<api-domain>",
    "CHOWKIDAR_DEMO_ROLE": "analyst"
  }
}
```

The demo login endpoint is disabled when `AUTH_MODE=supabase`; set `CHOWKIDAR_MCP_TOKEN` to a valid Supabase bearer token in that case.

---

## Remote access: Streamable HTTP + tunnel

Stdio only works for an MCP host on the same machine. To let a remote agent or a
judge connect by URL, serve the same read-only tools over Streamable HTTP and
publish them through a Cloudflare quick tunnel:

```bash
# Terminal 1 — API (see Prerequisites)
make api

# Terminal 2 — MCP over HTTP at http://127.0.0.1:8765/mcp
export CHOWKIDAR_MCP_HTTP_TOKEN=$(openssl rand -hex 16)   # share this with the client
make mcp-http

# Terminal 3 — public https://<random>.trycloudflare.com URL
make mcp-tunnel
```

Client configuration for a URL-based MCP host:

```json
{
  "mcpServers": {
    "chowkidar": {
      "url": "https://<random>.trycloudflare.com/mcp",
      "headers": { "Authorization": "Bearer <CHOWKIDAR_MCP_HTTP_TOKEN>" }
    }
  }
}
```

The tunnel is ephemeral and exposes only the read-only tools. `make mcp-http`
refuses to start without `CHOWKIDAR_MCP_HTTP_TOKEN`, and the server rejects
requests without the matching bearer token. `--host`, `--port`,
`CHOWKIDAR_MCP_HOST`, and `CHOWKIDAR_MCP_PORT` change the bind address;
`--allow-unauthenticated` is loopback-only.

**Tunnel verification (2026-10-31):** a Cloudflare quick tunnel was started
against the local HTTP endpoint. Over the public HTTPS URL, `initialize` returned
`401` without `Authorization`, `200` with the bearer token, and `tools/list`
returned the six read-only tools. The quick-tunnel URL was ephemeral and was
shut down after verification. There is **no persistent public MCP endpoint**,
and the hosted pilot does not expose MCP. Do not present the expired quick
tunnel as a live demo URL.

---

## Tools

### 1. `chowkidar-risk` Tools (`app.mcp.server`, port 8765)

| Tool | Arguments | Returns |
|---|---|---|
| `dashboard_summary` | — | Company posture, counts, top risks, source health |
| `list_open_risks` | `priority?`, `limit?` | Open risks sorted by score, with counts by priority |
| `get_risk` | `risk_id` | Risk, score breakdown, evidence, actions, approvals |
| `list_pending_approvals` | — | Human decisions waiting in the queue |
| `supply_chain_graph` | — | Nodes, edges, and counts by kind |

### 2. `chowkidar-evidence` Tools (`app.mcp.evidence_server`, port 8766)

| Tool | Arguments | Returns |
|---|---|---|
| `search_evidence` | `query`, `limit?` | Cited source chunks from hybrid retrieval |
| `search_evidence_with_graph` | `query`, `limit?`, `hops?` | Graph RAG: cited chunks with linked entities, resolved entities, the traversed subgraph (nodes and edges, inferred edges flagged), readable traversal paths, evidence reached only through the graph, and `graph_backend` (`postgres`, or `neo4j` when that optional backend served the walk) |
| `verify_citation` | `quote`, `chunk_id?` | Whether the quote appears verbatim in a retrieved chunk |
| `get_regulatory_source` | `stream_key` | Monitored streams that match |
| `list_active_obligations` | `limit?` | Obligation nodes from the graph |

### 3. `chowkidar-warehouse` Tools (`app.mcp.warehouse_server`, port 8767)

Every tool is a GET against the REST API (`/api/v1/warehouse/summary`, `/views/{view}`, `/insights`). It cannot run ad-hoc SQL, export files, or force a snapshot refresh.

| Tool | Arguments | Returns |
|---|---|---|
| `warehouse_status` | — | DuckDB version, tables, row counts, last snapshot time |
| `risk_distribution` | `limit?` | Risk count, average/max score, share and rank per jurisdiction x supplier tier |
| `supplier_exposure` | `limit?` | Open risks, total/max score and signal count per supplier, ranked |
| `audit_integrity` | `limit?` | Audit events per actor and broken hash-chain links (plus a total) |
| `signal_anomalies` | `as_of?` (YYYY-MM-DD) | Per-source daily signal-volume anomalies with the statistic, threshold and a plain-language explanation; an empty list is a valid answer |
| `risk_score_statistics` | — | Score mean/median/p90/IQR outliers, supplier HHI concentration, severity x likelihood matrix |

Prompt: `anomaly_briefing_prompt(as_of?)`. Resource: `chowkidar://warehouse-methods` (the tests and thresholds, generated from the same constants the code uses).

```bash
make mcp-warehouse                                   # stdio
CHOWKIDAR_MCP_HTTP_TOKEN=... make mcp-warehouse-http # Streamable HTTP on :8767/mcp
```

**Verified with the official MCP Inspector CLI (2026-12-10, stdio, local seeded API).** The Inspector spawns stdio servers with a minimal environment, so pass the API URL with `-e`:

```bash
cd apps/api
npx -y @modelcontextprotocol/inspector --cli -e CHOWKIDAR_API_URL=http://127.0.0.1:8000 \
  uv run --project . python -m app.mcp.warehouse_server --method tools/list
# -> 6 tools: warehouse_status, risk_distribution, supplier_exposure,
#    audit_integrity, signal_anomalies, risk_score_statistics
npx -y @modelcontextprotocol/inspector --cli -e CHOWKIDAR_API_URL=http://127.0.0.1:8000 \
  uv run --project . python -m app.mcp.warehouse_server --method tools/call --tool-name signal_anomalies
# -> {"as_of": "...", "anomalies": [], "sources": [...5 sources...], "thresholds": {...}}
```

With the seeded demo data the honest result is **no anomalies**: the fixture signals are sparse and older than most of the 90-day window. The detector itself is tested against synthetic series with known spikes and drops (`tests/test_insights.py`).

### Prompts

Each server has one prompt: `risk_review_prompt` (risk), `citation_audit_prompt(claim_text)` (evidence: search, then `verify_citation` on any quote relied on, no legal advice) and `anomaly_briefing_prompt` (warehouse, above).

`risk_review_prompt(risk_id)` builds a conservative review prompt that tells the model to:

1. fetch the risk,
2. search the exact cited language,
3. separate facts, potential exposure, and open questions,
4. avoid legal advice and compliance claims,
5. end with the human decision to record.

### Resources

- `chowkidar://methodology` (risk) documents the score formula, priority bands, evidence rules, verifier, and approval boundary.
- `chowkidar://regulatory-streams` (evidence) lists the monitored streams and their sync modes.
- `chowkidar://warehouse-methods` (warehouse) documents the anomaly tests and thresholds.

---

## Example session

```text
User: What are the most urgent supplier risks for Padma Apparel?

Agent → dashboard_summary
Agent → list_open_risks(priority="critical")

Agent: Three critical risks:
1. Cotton origin documentation is incomplete for US-bound order LT-4412
   (Sunrise Cotton Growers, score 100).
2. Supplier code and risk mapping are not aligned with CSDDD due diligence
   (Dhaka Knit Composite, score 83.8).
3. Potential UFLPA ownership match requires enhanced due diligence
   (SinoFab Chemicals, score 82.5, in review).

All three are reviewable signals, not legal conclusions. The first has
four pending remediation actions. Human approval is required before any
supplier action is recorded.
```

---

## Safety boundaries

- Read-only tools only; no approval, mutation, pipeline, or report tools.
- HTTP/SSE fails closed without `CHOWKIDAR_MCP_HTTP_TOKEN`; the unauthenticated mode is loopback-only.
- Every evidence result keeps its citation label, URL, and signal deep link.
- Tool descriptions and the methodology resource state the not-legal-advice boundary.
- Errors from the API are surfaced as tool errors rather than fabricated data.
- The server does not log prompts or responses.
- The demo role is intentionally the least-privileged role that can read the workspace (`analyst`); it cannot record approvals.

---

## Testing the server

List tools and resources:

```bash
cd apps/api
uv run python - <<'PY'
import asyncio
from app.mcp.server import mcp

async def main():
    print([tool.name for tool in await mcp.list_tools()])
    print([prompt.name for prompt in await mcp.list_prompts()])
    print([str(resource.uri) for resource in await mcp.list_resources()])

asyncio.run(main())
PY
```

Call a tool against a running API:

```bash
cd apps/api
uv run python - <<'PY'
import asyncio
from app.mcp.server import api, mcp

async def main():
    try:
        result = await mcp.call_tool("dashboard_summary", {})
        print(result)
    finally:
        await api.close()

asyncio.run(main())
PY
```

The servers are covered by API contract tests and startup smoke tests. `chowkidar-warehouse` was additionally exercised end to end with the MCP Inspector CLI (see above) and is covered by `tests/test_mcp_warehouse.py`. All three servers and Fetch were called from Claude Code (see [Using the servers from Claude Code](#using-the-servers-from-claude-code)).

---

## MCP servers we USE (third-party)

The servers above are ones Chowkidar **builds**. Chowkidar also **consumes** one
third-party MCP server: the API itself is the MCP host/client. (The same Fetch
server is also registered in `.mcp.json` for MCP hosts such as Claude Code; that
is separate from the product path below.)

| Field | Value |
|---|---|
| Server | Fetch (`mcp-server-fetch` on PyPI, server name `mcp-fetch`) |
| Vendor | Official MCP reference servers ([modelcontextprotocol/servers](https://github.com/modelcontextprotocol/servers), `src/fetch`) |
| Host / client | Chowkidar API, via the MCP Python SDK (`mcp.client.stdio.stdio_client` + `ClientSession`) in `apps/api/app/mcp/clients/fetch_client.py` |
| Transport | stdio; the API spawns `python -m mcp_server_fetch` as a subprocess per request |
| Tools called | 1: `fetch` (arguments `url`, `max_length`) |
| Product path | `POST /api/v1/signals/{signal_id}/enrich` (analyst or admin; rate-limited; audited) |
| Opt-in | `MCP_FETCH_ENABLED=false` by default; disabled returns `409` and spawns nothing. Not enabled on the hosted pilot |
| Permission boundary | Read-only HTTP GET of public `http`/`https` URLs. See the guards below |

What the endpoint does: it fetches the signal's stored source URL through the
`fetch` tool and saves the page text (markdown) under the signal's
`metadata.enrichment` with provenance: `via: "mcp:fetch"`, server name and
version, transport, tool, `fetched_at`, `chars`, `truncated` and `elapsed_ms`.
It writes a `signal.enriched` audit event. It never changes `raw_text`, which
stays the cited evidence the pipeline extracts and quotes from. The enrichment
text is not passed to the LLM pipeline. A refused URL returns `422`, a timeout
`504`, and any other failure `502`. Failures are audited as
`signal.enrich_failed`. The endpoint never reports success for a failed fetch.
In a live check against seeded signal URLs, `dhs.gov` fetched successfully.
`federalregister.gov` was refused by its robots.txt and EUR-Lex returned HTML
the server could not simplify. Both came back as audited `502`s.

Guards, in order:

1. **SSRF allowlist** (in Chowkidar, before spawning): `http`/`https` only, no
   embedded credentials, no `localhost`. The host must resolve only to public
   addresses: private, loopback, link-local (including `169.254.169.254`),
   multicast, reserved and IPv4-mapped equivalents are refused.
2. **Server-side guard**: Chowkidar never passes `--allow-private-ips`, so the
   Fetch server's own private-address check stays on and re-checks at connect
   time, which also covers DNS rebinding. Chowkidar never passes
   `--ignore-robots-txt`, so robots.txt is honoured. `--no-readability-js` keeps
   the server from starting Node.js.
3. **Limits**: `MCP_FETCH_TIMEOUT_SECONDS` caps the whole session (spawn,
   handshake and call) and is also passed as `--timeout-ms`.
   `MCP_FETCH_MAX_CHARS` is sent as `max_length` and enforced again on the
   result.
4. **Untrusted content**: fetched text goes through the same PII redaction the
   LLM gateway and verifier use (`app.core.security.redact_pii`). Prompt-injection markers
   (`has_prompt_injection`) are flagged as `prompt_injection_suspected`.

Try it:

```bash
make mcp-fetch-smoke          # real round trip to https://example.com (network)
# or, with the API running and MCP_FETCH_ENABLED=true:
curl -s -X POST -H 'X-Demo-Role: analyst' \
  http://localhost:8000/api/v1/signals/<signal_id>/enrich
```

Tests: `apps/api/tests/test_mcp_fetch_client.py` covers success, disabled,
timeout, tool error, the SSRF guard and role gating with a mocked MCP session.
The opt-in test that really spawns the server (`RUN_MCP_FETCH_INTEGRATION=1`)
is run by `make mcp-fetch-smoke`.
