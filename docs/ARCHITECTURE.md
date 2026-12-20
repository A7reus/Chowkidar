# Chowkidar — Architecture

**Status:** local-first implementation validated; hosted API and web builds are live. Netlify is the primary web origin with production browser QA passed 2/2; Vercel remains a secondary fallback. See [`CLOUD_DEPLOYMENT_STATUS.md`](CLOUD_DEPLOYMENT_STATUS.md).
**Last updated:** 2026-12-11 (reconciled with PRs #7–#23; `main` at `b5f5870`)

---

## 1. System shape

```
┌────────────────────────────────────────────────────────────────────┐
│ Next.js console (Netlify primary, Vercel fallback)                 │
│ Dashboard · Signals · Risks · Approvals · Reports · Graph · Search │
│ Sources · Audit · Evals · public /docs · i18n (EN/BN) · CSP        │
└───────────────────────────────┬────────────────────────────────────┘
                                │ REST /api/v1 + OpenAPI types; SSE run events
┌───────────────────────────────▼────────────────────────────────────┐
│ FastAPI (Render Docker)                                            │
│ auth · dashboard · signals · risks · actions · approvals · audit   │
│ reports · graph · search · evals · pipeline (+SSE) · warehouse     │
│ sources/uploads · suppliers/import · public status · webhooks      │
│ internal (key) · Fetch MCP client      3 MCP servers (stdio/HTTP)  │
└───────────────┬──────────────────────────────┬─────────────────────┘
                │                              │
┌───────────────▼──────────────┐   ┌───────────▼─────────────────────┐
│ Postgres + pgvector          │   │ Neo4j (optional, self-hosted)   │
│ signals, obligations, risks, │──▶│ graph projection (graph-sync);  │
│ evidence, actions, approvals │   │ Cypher traversal, PG fallback   │
│                              │   └─────────────────────────────────┘
│ audit events, evals, reports │
└───────────────┬──────────────┘
                │
┌───────────────▼────────────────────────────────────────────────────┐
│ LangGraph pipeline                                                 │
│ ingest → triage → extract → map → score → remediate → verify       │
│ verify ⇄ repair (one bounded cycle) → persist                      │
│ LiteLLM providers / deterministic mock fixtures                    │
└────────────────────────────────────────────────────────────────────┘
```

The pilot keeps a seeded Postgres database so the story is reproducible. Connectors and the agent pipeline can run again over the same signals; mutation tools are role-gated and audited. The hosted service runs `DATA_MODE=hybrid`, `LLM_MODE=hybrid`, and the scheduler; Federal Register live sync is verified, while GDELT falls back under its public rate limit. Hosted live LLM inference is verified (`llm_live_ready=true`; a `mode=live` pipeline run produced a model-generated rationale with confidence `0.96`), and deterministic fallback remains available when providers fail. Provider keys are set in Render and the gitignored local `.env`; they are never committed.

---

## 2. Monorepo

```
apps/
  api/        FastAPI, SQLAlchemy, Alembic, LangGraph, MCP
  web/        Next.js App Router console
data/
  fixtures/   Fictional company, suppliers, signals, evidence
evals/        Golden cases and runner
infra/        Docker Compose (Postgres, optional Neo4j and n8n), n8n workflow, Render blueprint
prompts/      Master prompt used for the build
docs/         Architecture, sources, deployment, build log
scripts/      Local development helpers
```

Root tooling: pnpm workspaces + Turborepo, Makefile, Ruff, Pyright, ESLint, Vitest, pytest, Playwright.

---

## 3. Data model (core)

| Table | Purpose |
|---|---|
| `companies` | Demo exporter and report header |
| `users` | Provisioned workspace identities; local source of truth for role/name/active status |
| `suppliers` | Tier, country, category, ownership, risk notes |
| `sources` | Regulatory/sanctions/news streams and sync health |
| `signals` | Normalized source events with raw text, URL, jurisdiction, severity |
| `obligations` | Extracted obligations with citation quote, section, effective date |
| `risks` | Scored exposure linked to company, supplier, and obligation |
| `risk_evidence` | Verbatim quote, citation URL, confidence, support label |
| `remediation_actions` | Proposed owner, due date, priority, status, automation flag |
| `approvals` | Human decision requests with assigned approver and rationale |
| `audit_events` | Append-only events with previous hash and event hash |
| `evidence_chunks` | Retrieval units with embedding and section path |
| `report_runs` | Generated audit-pack metadata, backend, checksum, size, and optional inline bytes |
| `agent_runs` | Pipeline run status, counts, errors, trace ID |
| `eval_runs` / `eval_cases` | Golden-set results and metric gates |

The Alembic baseline enables `vector` and creates an HNSW index for evidence embeddings.

---

## 4. Data streams

Primary demo streams:

1. **Bangladesh Bank** — foreign-exchange and export-proceeds circulars. Ingested via the regulatory web scraper connector (`apps/api/app/connectors/web_scraper.py`, DOM table & Playwright) with fixture fallback.
2. **EU regulatory** — CSDDD / due-diligence signals. Web scraper (DOM) with labelled sample fallback.
3. **UFLPA / DHS** — forced-labour entity and traceability signals. Web scraper (DOM) with labelled sample fallback.
4. **GDELT** — global operational news for corroboration and supplier events. Live connector; rate-limited, hybrid fallback.
5. **US Federal Register** — trade and supply-chain rules. Live connector.
6. **Trade & labour feeds** (`trade_feeds`) — seven public UK/US/EU government RSS/Atom feeds, parsed with `defusedxml` (`apps/api/app/connectors/rss.py`). Seeded locally; added to the hosted pilot on 2026-12-12 with `scripts/ensure_sources.py`.

When a web-scraper page cannot be read or parsed, the connector returns built-in sample bulletins; since PR #22 such a batch is labelled `fixture_fallback`/`degraded` (hybrid) or `live_failed`/`error` (live), never `live`.

Each source has a `stream_key`, `connector_key`, jurisdiction, status, last sync, `last_sync_mode`, `last_signal_count`, and a sanitized `last_error`. The seed includes 13 signals across the original five streams; the RSS/Atom source and the upload-only "Uploaded documents" source start empty. Uploaded documents (`POST /api/v1/sources/uploads`) become signals with evidence chunks under that source, deduplicated by SHA-256; supplier registries are imported with `POST /api/v1/suppliers/import` (see `docs/API.md`). The in-process APScheduler job runs the live-capable sources when `ENABLE_SCHEDULER=true`; it is running on Render. As an external alternative, an n8n workflow can drive the key-protected `/api/v1/internal` routes (verified locally; see [`AUTOMATION.md`](AUTOMATION.md)). `DATA_MODE=fixture|hybrid|live` is implemented; a failed hard live run is surfaced as `live_failed`, not a fake healthy sync.

See [`DATA_SOURCES.md`](DATA_SOURCES.md).

---

## 5. Agent pipeline

LangGraph state machine (`apps/api/app/agents/pipeline.py`):

1. **Ingest** — load recent signals, optionally filtered by source IDs or signal IDs, skipping signals that already have obligations.
2. **Triage** — weighted rules over the company profile (sector, geography, named suppliers, trade countries, obligations) set off-profile signals aside with recorded reasons; in live mode a model reviews borderline cases.
3. **Extract** — produce an `ExtractedObligation` with a citation quote and URL. Live mode calls Gemini Flash via LiteLLM; failures fall back to the deterministic extractor.
4. **Map** — map the obligation to a supplier/company risk with category, severity, likelihood, exposure, and evidence.
5. **Score** — compute the deterministic weighted score outside the LLM.
6. **Remediate** — draft two or more actions with owner role, priority, due date, and automation flag.
7. **Verify** — deterministic verifier checks quote grounding, citation URL, prohibited legal-advice language, prompt-injection markers, and evidence presence. Live mode can add a verifier model pass; deterministic checks still gate the result.
8. **Repair (conditional)** — if any risk is unresolved and the attempt budget allows, re-retrieve a verbatim quote and citation from the signal/chunks, then re-verify. The loop is bounded to one cycle by default (`PIPELINE_MAX_REPAIR_ATTEMPTS=1`) and never changes severity or invents evidence. Unresolved risks are persisted as `needs_review`.
9. **Persist** — write obligation, risk, evidence, actions, agent run, and audit event in a nested transaction per risk.

Pipeline runs are exposed as `POST /api/v1/pipeline/run` (synchronous) and `POST /api/v1/pipeline/runs` (background, `202`), and recorded in `agent_runs`. The run output stores `repair_attempts`, routing events, and per-risk verification status; risk `extra` stores the repair attempts that touched it.

**Live progress.** Every node publishes `node_started`/`node_finished`/`node_failed` events to an in-process bus. `GET /api/v1/pipeline/runs/{id}/events` streams them as Server-Sent Events with heartbeats and `Last-Event-ID` replay; the dashboard strip reads the stream and falls back to polling. History is kept in memory (15 minutes, at most 64 runs) and only one background run per process is allowed, so this is correct only while the API runs as a single instance. Events carry counts and statuses, not signal text.

**Webhooks.** After commit, a run emits `pipeline.completed`, new critical/high risks emit `risk.created`, and approval decisions emit `approval.decided`, each HMAC-SHA256-signed, when `WEBHOOK_URLS` is set. Delivery is a best-effort background task (up to 3 attempts, SSRF-guarded, audited). Off on the hosted pilot.

### Model roles

| Purpose | Model | Fallback |
|---|---|---|
| Extraction | Gemini 3.5 Flash | Groq `gpt-oss-120b`, then optional Ollama |
| Classification/rationale | Groq `gpt-oss-120b` | Gemini 3.5 Flash, then optional Ollama |
| Verification (live) | Gemini 3.5 Flash (Pro slot) | Gemini 3.5 Flash, Groq, optional Ollama |
| Local-first | Ollama (`OLLAMA_MODEL`, default `qwen2.5:7b`; role-routed 4-model suite) | llama.cpp `llama-server` if enabled, then configured cloud providers, unless `LLM_LOCAL_ONLY=true` |
| Local (second runtime) | llama.cpp `llama-server` (`LLAMACPP_ENABLED`, `llamacpp/<alias>` via LiteLLM's OpenAI provider) | Last local fallback, or every role when Ollama is off |
| Offline/demo | Deterministic mock | — |
| Embeddings | `gemini-embedding-001` (hosted, `EMBEDDING_MODE=api`); BGE-M3 (optional) | Hash-based mock |

`LLM_MODE=mock` is the default for a reproducible local demo. `LLM_MODE=hybrid` tries a live provider and falls back deterministically; local hybrid runs succeeded with Gemini 3.5 Flash and Groq. `LLM_PREFER_LOCAL=true` routes every purpose to Ollama first but keeps configured cloud providers as fallback; `LLM_LOCAL_ONLY=true` excludes cloud providers and requires `OLLAMA_ENABLED=true`. A local smoke run with cached `qwen2.5:3b` completed with 0 errors, `repair_attempts=1`, and verification `needs_review`, and the 4-model suite passed a local benchmark 4/4; the default 7B model was not pulled, so no quality claim is made. llama.cpp routing is unit-tested (`tests/test_llamacpp_runtime.py`), but no llama.cpp benchmark has been recorded. A 90-second per-provider cooldown limits repeated timeouts. The hosted service reports `llm_mode=hybrid` and `llm_live_ready=true`; a hosted `mode=live` pipeline run on 2026-10-27 produced a model-generated rationale with confidence `0.96`, 0 errors, and 1 verified risk. Deterministic fallback remains available when a provider fails, and provider keys are never committed.

---

## 6. Scoring and prioritization

```
raw = severity_value × 0.40
    + likelihood_value × 0.35
    + exposure_value × 0.25

score = (raw / 4) × 100
```

Values are 1–4. Priority bands:

| Priority | Score |
|---|---|
| Critical | ≥ 80 |
| High | ≥ 60 |
| Medium | ≥ 35 |
| Low | < 35 |

The score breakdown is stored on the risk and shown in the UI, so the LLM cannot silently change the ranking. The LLM writes rationale, not the score.

---

## 7. Retrieval and evidence

- `evidence_chunks` stores source text with section paths, citation labels, and URLs.
- The chunker starts new chunks at recognized legal headings (`Article`, `Section`, `Chapter`, `Part`, `Annex`, `Schedule`, `Rule`, `Title`, `§`), prefixes document/jurisdiction/section, and marks metadata `chunking=structure-aware`. Long sections are split semantically where the embedding distance between adjacent sentences jumps (`semantic_split`), then capped in size, so a chunk can still split within one article.
- With `RAG_CONTEXTUAL_MODE=llm`, one model call per document writes a short context for each chunk (contextual retrieval); a failed call keeps the template header and records `contextual_fallback`. Feed items skip it to save free-tier quota.
- Retrieval combines pgvector cosine similarity with Postgres full-text search, then fuses results with reciprocal rank fusion and lexical reranking.
- `/api/v1/search` returns cited chunks, not generated answers. `/api/v1/search/graph` adds Graph RAG: entity resolution plus a 1–3 hop walk of the relational supply-chain graph ([`GRAPH_RAG.md`](GRAPH_RAG.md)).
- With `GRAPH_BACKEND=neo4j` the walk runs as a Cypher query over a Neo4j projection (`make graph-sync`, refreshed in the background after pipeline runs unless `GRAPH_SYNC_AFTER_PIPELINE=false`) and falls back to Postgres if Neo4j is unconfigured, unreachable or stale; responses say which backend served them. Parity with Postgres was 24/24 against a local Neo4j 5.26 container. The hosted pilot uses Postgres.
- Risk detail links each evidence quote back to its signal and source.
- The UI exposes a "show full chunk" control and suggested queries.

The hosted pilot embeds with `gemini-embedding-001` at 1024 dimensions; BGE-M3 is an optional local alternative; the default seed path uses deterministic mock vectors so the demo works without keys or a GPU.

---

## 8. Human-in-the-loop

- Four roles: **admin**, **analyst**, **approver**, **viewer**.
- Analysts/admins can run the pipeline, create risks/actions, sync sources, and generate reports.
- Approvers/admins can record an approval or rejection with a mandatory rationale (the web form asks for at least 12 characters; the API's `ApprovalDecisionRequest` enforces 5–3000).
- Viewers have read access and see lock indicators.
- Approval decisions are single-step for the demo, written to the audit trail with actor, timestamp, and rationale.
- Navigation remains visible but role-gated actions are disabled with an explanation; admin-only pages show an access-denied panel and a role-switch helper.

---

## 9. Audit integrity

`audit_events` is append-only by convention and API design:

- Each event stores `previous_hash` and `event_hash`.
- `event_hash = SHA-256(canonical payload + previous_hash)`.
- `GET /api/v1/audit/verify` recomputes the chain and returns validity, event count, and head hash.
- The audit page exposes integrity cards and expandable event payloads.

The chain detects edits or deletions within the application path; production would additionally restrict database roles and ship the head hash to external storage.

### Risk lineage

`GET /api/v1/risks/{id}/lineage` reconstructs the record’s provenance from the
source through the signal, obligation, risk, evidence, actions, and approvals to
generated reports and audit events. The pipeline persists its `trace_id` in
`risks.metadata`; seeded demo risks use the fixture agent-run trace. The risk
detail page renders the chain, trace ID, linked reports, and recent audit events.
Reports are matched by the `risk_ids` list stored in `report_runs.summary`.
Audit events are matched by entity ID and by `risk_id` in the event payload; the
pipeline-run event is matched by trace ID.

The view is a read-model over existing tables. It does not add OpenTelemetry,
OpenLineage, Phoenix, or a cost/latency dashboard, and those are not claimed.

---

## 10. Reports

Three formats share one data snapshot:

- **PDF** — ReportLab, board-ready audit pack with methodology and limitations.
- **JSON** — machine-readable evidence and action records.
- **Markdown** — review-friendly text for tickets or email.

Report bytes are rendered in memory, hashed with SHA-256, and stored by the
selected backend:

- `local` — `REPORT_STORAGE_DIR` (offline demo; `/tmp/reports` on Render Free).
- `database` — `report_runs.content` in Postgres; durable without object storage.
- `supabase` — private Supabase Storage bucket; falls back to Postgres if the
  bucket/upload is unavailable.

Downloads always go through the authenticated API, with ETag, checksum, and
`Cache-Control: private, no-store`. Supabase Storage buckets are not public.

---

## 11. Frontend

- Next.js 16.4.6 App Router with route groups `(auth)` and `(app)`, plus a public `/docs` page (no login) that reads `GET /api/v1/public/status`. Translated 404 page, route-level error boundary and global fallback; per-page titles.
- Production builds send a Content Security Policy (`default-src 'self'`, `connect-src` limited to self and the API origin, `frame-ancestors 'none'`, `object-src 'none'`) plus X-Frame-Options, Referrer-Policy and Permissions-Policy.
- Typed API wrapper over generated OpenAPI schema types.
- TanStack Query for server state; Zustand for persisted session/identity and hydration.
- The login page asks `GET /api/v1/auth/config` and renders either demo role cards or an email/password form. Demo controls are hidden for managed accounts.
- React Hook Form + Zod for approvals, actions, and search.
- Cookie-based locale (`NEXT_LOCALE`) with English and Bengali for nearly all UI strings; dates and relative times use the date-fns Bengali locale in `bn`. A Vitest check fails if a key is missing from either locale.
- Recharts for posture/trend; D3 (`d3-scale`, `d3-hierarchy`) for the severity × likelihood risk heat-map and the supplier-exposure treemap; React Flow for the supply-chain graph.
- The dashboard agent strip reads the pipeline SSE stream with a `fetch` reader (so it can send the bearer token) and animates node by node.
- Dark, dense operations-console visual language; Inter + Space Grotesk.

Role switching is a demo control: it reloads the app and issues a new demo token, so API authorization is exercised rather than simulated in the client. It is only shown for `is_demo` users. The `/settings` page shows profile, runtime modes, storage backend, and session controls.

---

## 12. API surface

Base: `/api/v1`

- `GET /healthz` (root), `GET /` (product metadata)
- `GET /auth/config`, `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `POST /auth/demo-login`, `GET /auth/demo-users`, `GET /auth/me`, `GET /auth/roles`
- `GET /dashboard/summary`
- `GET /signals`, `GET /signals/{id}`, `POST /signals/{id}/enrich` (Fetch MCP, opt-in)
- `GET/POST /risks`, `GET /risks/{id}`, `GET /risks/{id}/lineage`, `GET/POST /risks/{id}/actions`, `GET /risks/{id}/approvals`
- `GET /actions/{id}`, `PATCH /actions/{id}`
- `GET /approvals`, `GET /approvals/pending-count`, `POST /approvals/{id}/decision`
- `GET /audit`, `GET /audit/verify`
- `GET /sources`, `POST /sources/{id}/sync`, `POST /sources/uploads`
- `GET /search`, `GET /search/graph`
- `GET /graph`
- `GET /suppliers`, `GET /suppliers/import/template`, `POST /suppliers/import`
- `GET /warehouse/summary`, `GET /warehouse/insights`, `GET /warehouse/views/{view}`, `POST /warehouse/sync`, `POST /warehouse/query`, `POST /warehouse/export`, `GET /warehouse/exports/{file}`
- `POST /pipeline/run`, `POST /pipeline/runs`, `GET /pipeline/runs`, `GET /pipeline/runs/{id}`, `GET /pipeline/runs/{id}/events` (SSE)
- `GET /webhooks/status`, `POST /webhooks/test` (admin)
- `GET /internal/sources`, `POST /internal/sources/{slug}/sync`, `POST /internal/pipeline/run` (`X-Internal-Key`; `404` while `INTERNAL_API_KEY` is unset, as on the hosted pilot)
- `GET /public/status` (no auth; aggregates only; cached and rate-limited per IP)
- `GET /reports`, `POST /reports`, `GET /reports/{id}`, `GET /reports/{id}/download`, `GET /reports/{id}/file`
- `GET /evals/summary`, `POST /evals/run`
- `GET /meta`

OpenAPI JSON: `/openapi.json`. The web app’s schema types are generated from it.

### MCP servers

Chowkidar exposes **three dedicated read-only** FastMCP servers:
1. `chowkidar-risk` (`apps/api/app/mcp/server.py`, port 8765): 5 tools (`dashboard_summary`, `list_open_risks`, `get_risk`, `list_pending_approvals`, `supply_chain_graph`), 1 prompt, 1 resource.
2. `chowkidar-evidence` (`apps/api/app/mcp/evidence_server.py`, port 8766): 5 tools (`search_evidence`, `search_evidence_with_graph`, `verify_citation`, `get_regulatory_source`, `list_active_obligations`), 1 prompt, 1 resource.
3. `chowkidar-warehouse` (`apps/api/app/mcp/warehouse_server.py`, port 8767): 6 tools (`warehouse_status`, `risk_distribution`, `supplier_exposure`, `audit_integrity`, `signal_anomalies`, `risk_score_statistics`), 1 prompt, 1 resource.

All three call the REST API (`CHOWKIDAR_API_URL`, default `http://127.0.0.1:8000`), so the API must be running. They operate over stdio (default) or Streamable HTTP/SSE (`--transport http` or `sse`). HTTP/SSE fail closed: `CHOWKIDAR_MCP_HTTP_TOKEN` is required, and `--allow-unauthenticated` is restricted to a loopback host. `make mcp-risk-http` refuses to start without a token; `make mcp-tunnel` was executed once on 2026-10-31 and verified over a temporary Cloudflare quick tunnel. The quick-tunnel URL was ephemeral and is closed; the hosted demo does not expose MCP. The project `.mcp.json` registers the three servers and the official Fetch server; Claude Code was used as the host for all four. The MCP servers are not in the pipeline path and cannot approve or mutate anything.

The API is also an MCP **client**: `POST /signals/{id}/enrich` calls the official Fetch MCP server over stdio (opt-in with `MCP_FETCH_ENABLED`, SSRF-guarded, audited; off on the hosted pilot). See [`MCP.md`](MCP.md).

---

## 13. Security and privacy

- **Dev mode:** demo JWT bearer tokens signed with `DEV_JWT_SECRET`; demo endpoints only work when `AUTH_MODE=dev` and `DEMO_MODE=true`.
- **Supabase mode:** the API proxies password/refresh/logout to Supabase Auth, verifies access tokens against the project JWKS, and maps the verified identity to the local `users` table. The local table is authoritative for role/name/active status; Supabase `app_metadata.role` is not trusted.
- Role checks in API dependencies, not only in the UI.
- CORS restricted by `CORS_ORIGINS`.
- Sliding-window rate limits on auth and mutating endpoints; process-local for the single Render instance.
- Report downloads are authenticated and never expose storage paths or public bucket URLs.
- PII redaction (email, phone, NID, passport) before LLM and verifier processing; raw source text remains stored for evidence. IBAN is **not** in the current pattern set.
- Prompt-injection markers detected and treated as review findings.
- Prohibited legal-advice phrases block verification.
- Outbound webhooks are signed with HMAC-SHA256 over timestamp and body, refuse private/link-local/credentialed targets (https only outside development), do not follow redirects, and never log the secret or URL path.
- Internal automation routes compare `X-Internal-Key` in constant time and return `404` while the key is unset or a placeholder.
- The public status endpoint returns aggregates only (no user, supplier or evidence content).
- Uploads are size-capped and content-sniffed (type must match the extension); XML (RSS, XLSX) is parsed with `defusedxml`.
- Sentry hooks for API errors; PostHog is anonymized and optional.
- Secrets live in `.env` locally and platform env vars in deployment; `.env` is gitignored.

---

## 14. Evaluation

The `/evals` page reports five gates over a 13-case golden set (`golden-set-v2`):

1. Extraction accuracy
2. Citation coverage
3. Verifier pass rate
4. No-legal-advice rate
5. Priority agreement

Current mock-path result: **13/13 cases**, all metrics **1.0**. The golden set and expected keywords were authored together, so this demonstrates pipeline-contract compliance and citation grounding across every seeded signal, not generalization to unseen regulations. Live Gemini/Groq routes have been smoke-tested but are not benchmarked here.

---

## 15. Deployment topology

| Layer | Target | Status |
|---|---|---|
| Web | Netlify Free, package directory `apps/web` | Live production pilot; primary origin |
| Web fallback | Vercel Hobby, `apps/web` root | Live secondary; DNS variability caveat on some networks |
| Web fallback 2 | Render Node free, Next.js standalone | Optional; currently `502`, check logs |
| API | Render Docker free, Singapore; `STORAGE_BACKEND=database` | Live: `/healthz` healthy, `auth_mode=supabase`, `demo_mode=false` |
| Database | Supabase Postgres + pgvector, Tokyo | Live: migrated and seeded |
| Auth | Supabase Auth proxy | Live: email/password, JWKS verification, four provisioned accounts, demo login disabled |
| Report storage | Postgres (default hosted) or Supabase Storage | Live on Postgres; checksum-verified across a Render redeploy; Storage optional |
| Graph | Postgres (`GRAPH_BACKEND=postgres`) | Hosted pilot uses Postgres. The optional Neo4j backend (`GRAPH_BACKEND=neo4j`, see `docs/GRAPH_RAG.md`) is verified locally against Neo4j 5.26 Community; no hosted Neo4j/Aura instance |
| Scheduling | In-process APScheduler (`ENABLE_SCHEDULER=true`) | Deployed and verified at `d1f285f50e67`; first cycle GDELT `09:29:36Z` (`fixture_fallback`) and Federal Register `09:30:00Z` (`live`), next run `10:29:36Z` |
| Automation | Signed webhooks + n8n via `/api/v1/internal` | Verified locally only; on the hosted pilot `WEBHOOK_URLS` and `INTERNAL_API_KEY` are unset (webhooks off, internal routes `404`) |
| Local LLMs | Ollama, llama.cpp | Local only; not on Render |
| Live progress | In-process SSE event bus | Deployed; correct for the single Render instance |
| Monitoring | Sentry + PostHog | Optional keys pending |

See [`CLOUD_DEPLOYMENT_STATUS.md`](CLOUD_DEPLOYMENT_STATUS.md) for URLs and verification details.

See [`DEPLOYMENT.md`](DEPLOYMENT.md).

---

## 16. Known trade-offs

- The public deployment uses Supabase Auth, not demo auth. The local demo adapter remains for offline reproducibility and is selected only with `AUTH_MODE=dev` + `DEMO_MODE=true`.
- Browser tokens are stored in local storage; a hardened deployment should use HttpOnly cookies.
- Rate limiting and the pipeline event bus are process-local, suitable for one Render instance; more instances would need Redis or Postgres `LISTEN/NOTIFY`.
- Mock mode prioritizes deterministic storytelling over live model variability. Hybrid mode is available but remains non-deterministic; the deterministic verifier and human approval still gate output.
- Federal Register and GDELT are live API connectors; Bangladesh Bank, EUR-Lex and UFLPA depend on heuristic scraping of each portal's markup, with a labelled sample fallback. GDELT's public rate limit can force a labelled fallback. The RSS feeds are general newsrooms, so triage carries the relevance load.
- Local Ollama routing is implemented and benchmarked locally; llama.cpp routing is unit-tested but not benchmarked. The default 7B model, hosted local inference, and model-quality/latency claims remain out of scope.
- MCP HTTP/SSE is opt-in and fail-closed. The only external MCP server in the product path is Fetch, and it is opt-in. A Cloudflare quick tunnel was verified once on 2026-10-31, but the URL was ephemeral and is closed; no persistent public MCP endpoint exists.
- Chunking starts at recognized legal headings and splits long sections semantically; a chunk can still split mid-article.
- Webhook delivery is best effort with no durable outbox; a crash or Render spin-down can drop a delivery.
- Neo4j is optional; the hosted pilot uses Postgres for graph reads.
- The repair loop is bounded and deterministic; it does not guarantee that every risk becomes `verified`.
- The graph has a compact fixed layout for 30 nodes; very large supply chains need clustering.
- Reports default to Postgres on hosted deployments; Supabase Storage is an optional adapter.
- The golden set is small and hand-built.
- No legal/compliance advisor was available; conservative language and human approval are the mitigation, not a substitute for counsel.
