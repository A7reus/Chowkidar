# Chowkidar — API

**Base URL:** `https://chowkidar-api.onrender.com` (hosted production pilot) or
`http://localhost:8000` (local)

The hosted service is a single-workspace production pilot with Supabase
email/password auth and durable Postgres reports. Its data and LLM modes are
reported by `/healthz` and `/api/v1/meta`; do not assume live ingestion or live
inference without checking those fields. See [`LIMITATIONS.md`](LIMITATIONS.md).

OpenAPI: `/openapi.json` · Interactive docs: `/docs`

The web client's TypeScript schema is generated from this OpenAPI document.

---

## 1. Authentication

Two adapters are selected by `AUTH_MODE`:

| Mode | Client flow | API behavior |
|---|---|---|
| `dev` | `POST /api/v1/auth/demo-login` with a role | Returns a short-lived demo JWT. Only available when `DEMO_MODE=true`. |
| `supabase` | `POST /api/v1/auth/login`, `/refresh`, `/logout` | Proxies Supabase Auth; verifies JWTs against the project JWKS; maps the identity to the local `users` table for role/name. |

Send the token as:

```http
Authorization: Bearer <access_token>
```

The local `users` table is authoritative for authorization. Supabase
`app_metadata.role` is not trusted. An authenticated Supabase user who is not
provisioned receives `403`.

### Auth endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/api/v1/auth/config` | public | `auth_mode`, `demo_mode`, `password_auth`, demo users (demo only) |
| `POST` | `/api/v1/auth/login` | public | Email/password login via Supabase |
| `POST` | `/api/v1/auth/refresh` | public | Refresh a Supabase session |
| `POST` | `/api/v1/auth/logout` | bearer | Best-effort Supabase revoke; the client always clears local state |
| `POST` | `/api/v1/auth/demo-login` | public | Demo role login; `403` outside demo mode |
| `GET` | `/api/v1/auth/demo-users` | public | Demo accounts; `404` outside demo mode |
| `GET` | `/api/v1/auth/me` | bearer | Current workspace identity |
| `GET` | `/api/v1/auth/roles` | public | Role names |

Login example:

```bash
curl -sS -X POST "$API/api/v1/auth/login" \
  -H 'Content-Type: application/json' \
  -d '{"email":"analyst@chowkidar.app","password":"..."}'
```

Response:

```json
{
  "access_token": "...",
  "token_type": "bearer",
  "refresh_token": "...",
  "expires_in": 3600,
  "expires_at": 1792825963,
  "user": {
    "id": "00000000-0000-0000-0000-000000000002",
    "email": "analyst@chowkidar.app",
    "name": "Rafiq Hasan",
    "role": "analyst",
    "is_demo": false
  }
}
```

---

## 2. Core endpoints

`GET /healthz` is public. Everything under `/api/v1` requires a bearer token
unless marked **public**.

| Method | Path | Roles | Notes |
|---|---|---|---|
| `GET` | `/healthz` | public | DB, auth, demo, LLM, data mode, connector/scheduler readiness, deployed revision |
| `GET` | `/api/v1/meta` | **public** | Company, six streams with connector/mode, live readiness, storage backend |
| `GET` | `/api/v1/dashboard/summary` | any | Counts, posture, sources, recent runs |
| `GET` | `/api/v1/signals` | any | Filters: source, severity, status, search |
| `GET` | `/api/v1/signals/{id}` | any | Signal detail |
| `POST` | `/api/v1/signals/{id}/enrich` | analyst/admin | Fetch the signal's source page through the Fetch MCP server and store it beside the evidence; `409` unless `MCP_FETCH_ENABLED=true`; rate-limited; see [`MCP.md`](MCP.md) |
| `GET` | `/api/v1/sources` | any | Source health, `last_sync_mode`, `last_signal_count`, sanitized `last_error` |
| `POST` | `/api/v1/sources/{id}/sync` | analyst/admin | Sync one source; `fixture`, `hybrid`, or `live` per `DATA_MODE`; rate-limited. The "Uploaded documents" source returns `409` (it is filled by uploads, not synced) |
| `POST` | `/api/v1/sources/uploads` | analyst/admin | Multipart document upload (PDF/TXT/Markdown/HTML) → one signal with evidence chunks; see [Bulk import](#bulk-import); rate-limited |
| `GET` | `/api/v1/risks` | any | Filters: priority, status, search |
| `GET` | `/api/v1/risks/{id}` | any | Score breakdown, evidence, actions |
| `PATCH` | `/api/v1/risks/{id}` | analyst/admin | Change the risk status |
| `GET` | `/api/v1/risks/{id}/lineage` | any | Source → signal → obligation → risk chain, trace ID, reports, audit events |
| `POST` | `/api/v1/risks/{id}/actions` | analyst/admin | Add a remediation action |
| `POST` | `/api/v1/risks/{id}/approvals` | analyst/admin | Request approval for one of the risk's actions (`action_id`, optional `assigned_to`, `note`) |
| `PATCH` | `/api/v1/actions/{id}` | analyst/admin | Update status/owner/due date |
| `GET` | `/api/v1/approvals` | any | Queue; filters by status |
| `GET` | `/api/v1/approvals/pending-count` | any | Badge count |
| `POST` | `/api/v1/approvals/{id}/decision` | approver/admin | Approve/reject; rationale required (the API accepts 5–3000 characters; the web form asks for at least 12); rate-limited |
| `GET` | `/api/v1/audit` | admin | Filtered audit events |
| `GET` | `/api/v1/audit/verify` | admin | Recompute the hash chain |
| `POST` | `/api/v1/pipeline/run` | analyst/admin | Run LangGraph pipeline synchronously and return the result; rate-limited |
| `POST` | `/api/v1/pipeline/runs` | analyst/admin | Start a run in the background; `202` with `run` and `events_url`; `409` (with `detail.run_id`) if one is already running; rate-limited |
| `GET` | `/api/v1/pipeline/runs` | analyst/admin | Recent runs |
| `GET` | `/api/v1/pipeline/runs/{id}` | analyst/admin | One run (polling fallback) |
| `GET` | `/api/v1/pipeline/runs/{id}/events` | analyst/admin | Live progress as `text/event-stream`; see [Live pipeline events](#live-pipeline-events-sse) |
| `GET` | `/api/v1/public/status` | **public** | Read-only aggregates for the `/docs` page; cached, rate-limited; see [Public status](#public-status) |
| `GET` | `/api/v1/search?q=` | any | Hybrid cited evidence search |
| `GET` | `/api/v1/search/graph?q=` | any | Graph RAG search: hybrid retrieval + 1-3 hop supply chain knowledge graph traversal |
| `GET` | `/api/v1/graph` | any | Supply-chain graph nodes/edges |
| `GET` | `/api/v1/suppliers` | any | Supplier list |
| `GET` | `/api/v1/suppliers/import/template` | any | CSV template for the supplier import |
| `POST` | `/api/v1/suppliers/import` | analyst/admin | Multipart CSV/XLSX supplier-registry import with per-row report and `dry_run`; rate-limited |
| `GET` | `/api/v1/warehouse/summary` | any | DuckDB warehouse tables, row counts, and status |
| `POST` | `/api/v1/warehouse/sync` | analyst/admin | Refresh in-process DuckDB snapshot from Postgres |
| `POST` | `/api/v1/warehouse/query` | analyst/admin | Execute preset OLAP view, or sandboxed read-only SQL (admin only) |
| `GET` | `/api/v1/warehouse/views/{view}` | analyst/admin | Read-only GET form of a preset view (same result as `POST /query`) |
| `GET` | `/api/v1/warehouse/insights` | any | Signal-volume anomalies, risk-score statistics, supplier concentration and the severity × likelihood matrix over the DuckDB snapshot; optional `as_of`, `refresh` |
| `POST` | `/api/v1/warehouse/export` | analyst/admin | Export warehouse table as Parquet (ZSTD) or CSV; `audit_events` is admin only |
| `GET` | `/api/v1/warehouse/exports/{file}` | analyst/admin | Download exported warehouse dataset (audit exports: admin only) |
| `GET` | `/api/v1/evals/summary` | analyst/admin | Latest eval metrics |
| `POST` | `/api/v1/evals/run` | analyst/admin | Re-run golden set; rate-limited |
| `GET` | `/api/v1/reports` | any | Report metadata |
| `POST` | `/api/v1/reports` | analyst/admin | Generate PDF/JSON/Markdown; rate-limited |
| `GET` | `/api/v1/reports/{id}` | any | Report metadata |
| `GET` | `/api/v1/reports/{id}/download` | any | JSON metadata/download descriptor |
| `GET` | `/api/v1/reports/{id}/file` | any | Authenticated bytes; ETag, checksum, `no-store` |
| `GET` | `/api/v1/webhooks/status` | admin | Whether outbound webhooks are on, redacted targets (scheme, host, fingerprint), signing state |
| `POST` | `/api/v1/webhooks/test` | admin | Send one signed `webhook.test` event to every target and return each outcome (single attempt); rate-limited |

### Automation endpoints (`/api/v1/internal/*`)

Machine-to-machine routes for n8n or any scheduler. They do **not** accept a
bearer token. They authenticate with an `X-Internal-Key` header that is compared
in constant time to `INTERNAL_API_KEY`. While that key is empty or one of the
example placeholders, every route returns `404`, so they are off by default.
A missing or wrong key returns `401`. Each route is rate-limited like the other
mutations and runs the same service code as the analyst routes. Audit events are
written with the actor `automation` (`automation@chowkidar.local`).

| Method | Path | Notes |
|---|---|---|
| `GET` | `/api/v1/internal/sources?live_only=true` | Sources by **slug** (`stream_key`, for example `us_federal_register`), connector and last sync mode |
| `POST` | `/api/v1/internal/sources/{slug}/sync` | Same behaviour as `POST /sources/{id}/sync`, but addressed by slug; `502` on a hard live failure |
| `POST` | `/api/v1/internal/pipeline/run` | Optional body `{"mode": "mock" \| "live", "source_slugs": [...]}`; default `mock` over all new signals |

```bash
curl -X POST -H "X-Internal-Key: $INTERNAL_API_KEY" \
  http://localhost:8000/api/v1/internal/sources/us_federal_register/sync
```

### Outbound webhooks

With `WEBHOOK_URLS` set, the API POSTs JSON for `risk.created` (critical and
high priority only), `approval.decided` and `pipeline.completed`. Delivery runs
in a background task after the database commit. Payload, signature header and
receiver verification are documented in [`AUTOMATION.md`](AUTOMATION.md#outbound-webhooks).

### Live pipeline events (SSE)

The dashboard starts a run with `POST /api/v1/pipeline/runs`, then reads
`GET /api/v1/pipeline/runs/{id}/events`. The browser uses `fetch()` with a
streaming reader, because `EventSource` cannot send the bearer header.

```
retry: 3000

id: 6
event: node_finished
data: {"node":"triage","duration_ms":12,"screened":3,"set_aside":1,"errors_added":0,"run_id":"…","seq":6,"type":"node_finished","ts":"…"}

: keep-alive
```

| Event | Payload (besides `run_id`, `seq`, `type`, `ts`) |
|---|---|
| `queued` | `trace_id`, `requested_mode` |
| `run_started` | `trace_id`, `mode` (effective), `requested_mode`, `nodes` |
| `node_started` | `node` (one of ingest, triage, extract, map, score, remediate, verify, repair, persist) |
| `node_finished` | `node`, `duration_ms`, aggregate counts for that node: ingest `signals`/`new_signals`; triage `screened`/`set_aside`; extract `obligations`; map `risks`; score `risks`/`priorities`; remediate `risks`/`actions`; verify `statuses`/`attempt`; repair `attempt`/`repaired`; persist `counts`; plus `errors_added` |
| `node_failed` | `node`, `error` (exception class name), `duration_ms` |
| `error` | `message`, `error` |
| `unavailable` | The run is `running` but this process has no live history for it; poll `GET /pipeline/runs/{id}` |
| `done` | `status`, `mode`, `message`, `counts`, `created_risk_ids`, `error_count`, `errors` (first 3, truncated), `repair_attempts`, `trace_id`, `finished_at`; `source: "database"` when rebuilt from `agent_runs` |

Behaviour:

- **Replay.** Each run keeps its event history in memory for 15 minutes after
  it finishes. A subscriber that connects late gets every event from `seq` 1;
  `Last-Event-ID` (or `?after=`) resumes after that `seq`. The stream ends
  after `done`. A finished run whose history has expired is answered with one
  `done` event built from `agent_runs`.
- **Isolation.** Events are kept per run id; a stream only carries its own run.
- **Heartbeat.** A `: keep-alive` comment every
  `PIPELINE_STREAM_HEARTBEAT_SECONDS` (default 15) while idle.
- **Disconnects.** The server stops and unsubscribes when the client goes
  away; the run itself continues.
- **Roles.** Same as running the pipeline: analyst or admin.
- **One process.** The pub/sub is in-process (`app/agents/pipeline.py`). The
  hosted API is a single Render instance, so the process that runs a pipeline
  is the one that streams it. With several instances, or after a restart, a
  client may get `unavailable` and must poll; a multi-instance deployment needs
  Redis pub/sub or Postgres `LISTEN/NOTIFY` behind the same interface. Only
  one background run is allowed per process at a time.
- `PIPELINE_NODE_DELAY_MS` (default `0`) adds a pause after each node. It is
  for local demos and screenshots only and must stay `0` when hosted.

### Public status

`GET /api/v1/public/status` needs no login. It returns aggregates only — no
risk titles, supplier or buyer names, quotes, user identities, prompts or
error strings — and is cached in-process for `PUBLIC_STATUS_CACHE_SECONDS`
(default 30, also sent as `Cache-Control: public, max-age=…`). If the database
is unreachable it returns `status: "degraded"` with modes only.

| Field | Contents |
|---|---|
| `app`, `version`, `revision` | App name, API version, deployed git revision (first 12 characters) |
| `status`, `database` | `ok`/`degraded`, `ok`/`unavailable` |
| `modes` | `auth_mode`, `demo_mode`, `llm_mode`, `llm_live_ready`, `llm_local_enabled`, `data_mode`, `embedding_mode`, `rag_contextual_mode`, `storage_backend`, `live_connectors`, `scheduler_enabled`, `scheduler_running`, `scheduler_next_run_at` |
| `counts` | `sources`, `signals`, `signals_set_aside`, `evidence_chunks`, `obligations`, `risks`, `open_risks`, `risks_by_priority` (open risks by critical/high/medium/low), `verified_risks`, `remediation_actions`, `approvals_pending`, `approvals_decided`, `reports`, `agent_runs` |
| `evals` | Latest eval run: `name`, `total_cases`, `passed_cases`, `pass_rate`, the five metric values, `generated_at` (no per-case results) |
| `audit` | `valid`, `events`, `head_prefix` (first 12 hex characters of the chain head), `last_event_at` |
| `last_pipeline_run` | `status`, `mode`, `started_at`, `finished_at`, numeric `counts` |
| `sources` | Per stream: `stream_key`, `name`, `jurisdiction`, `connector_key`, `status`, `last_sync_mode`, `last_synced_at` |
| `generated_at`, `cache_seconds` | When the snapshot was built, and the cache TTL |

---

## 3. Reports

`POST /api/v1/reports` accepts:

```json
{ "format": "pdf" }
```

Formats: `pdf`, `json`, `markdown`.

The API renders bytes in memory, computes SHA-256, and stores them via
`STORAGE_BACKEND`:

- `local` — API filesystem (`REPORT_STORAGE_DIR`).
- `database` — `report_runs.content` in Postgres.
- `supabase` — private Supabase Storage bucket; falls back to Postgres.

Downloads always pass through the API; storage paths and bucket credentials are
never returned. Response headers include `Content-Disposition`,
`Content-Length`, `Cache-Control: private, no-store`, `X-Content-Type-Options:
nosniff`, and an ETag derived from the checksum.

### Bulk import

Both endpoints take `multipart/form-data` with one `file` field. A request
without a `Content-Length` header is refused with `411`, and one whose
`Content-Length` exceeds the cap is refused with `413` before the body is
parsed. The file is parsed in memory; Chowkidar does not write it to disk
(Starlette may spool a multipart part over 1 MiB to a temporary file that is
deleted when the request ends). Both endpoints write a hash-chained audit
event.

**`POST /api/v1/suppliers/import`** — fields: `file` (CSV or `.xlsx`),
`dry_run` (`true`/`false`, default `false`).

- Columns: `name`, `country`, `tier` required; optional `category`, `status`
  (`active|inactive|onboarding|suspended`), `risk_level`
  (`low|medium|high|critical`), `contact_email`, `workers`, `factories`,
  `last_audit` (`YYYY-MM-DD`). Header aliases such as `Supplier Name` and
  `Country Code` are accepted.
- `country` accepts ISO 3166 alpha-2/alpha-3 codes or English names and is
  stored as the country name (e.g. `BD` → `Bangladesh`). `tier` is 1–4.
- Upsert key: case-insensitive supplier name + country, within the workspace
  company. Blank optional cells keep current values.
- Rows that fail validation, duplicate an earlier row in the same file, or
  start with a spreadsheet-formula character (`= + @`) are `rejected` with a
  reason; the rest are `created`, `updated` (with `changed_fields`) or
  `unchanged`. `dry_run=true` returns the same report and saves nothing.
- File-level errors return `422`: missing required columns, more than
  `SUPPLIER_IMPORT_MAX_ROWS` rows, binary/legacy `.xls` content, an `.xlsx`
  name on non-XLSX bytes, or a workbook that expands beyond 50× the cap.

**`POST /api/v1/sources/uploads`** — fields: `file`, optional `title`,
`jurisdiction` (2–10 capital letters, default `GLOBAL`), `run_pipeline`
(`true` runs the agent pipeline for this one signal), `pipeline_mode`
(`mock` default, or `live`).

- The type is sniffed from the bytes (PDF header, binary signatures, HTML
  markers) and must agree with the extension (`.pdf .txt .text .md .markdown
  .html .htm`); a mismatch or binary content returns `415`.
- PDF text comes from `pypdf` (no OCR — a scanned PDF with no text layer
  returns `422`); HTML is stripped to text with scripts/styles removed.
- Caps: `DOCUMENT_UPLOAD_MAX_BYTES` (`413`), `DOCUMENT_UPLOAD_MAX_PAGES`
  (`413`), `DOCUMENT_UPLOAD_MAX_CHARS` (text beyond it is truncated and the
  response says `truncated: true`).
- The signal's external id is `upload:<sha256>`; uploading the same bytes
  again returns `duplicate: true` with the existing signal and creates
  nothing. Provenance (filename, sha256, size, detected and declared content
  type, parser, pages, uploader id/email/role) is stored in the signal's
  metadata under `upload`.
- A pipeline failure is reported in `pipeline_error`; the upload stays saved.

---

## 4. Errors and limits

FastAPI error shape:

```json
{ "detail": "Human-readable message" }
```

Common statuses:

| Status | Meaning |
|---|---|
| `401` | Missing/expired token or invalid credentials |
| `403` | Authenticated but not provisioned/authorized |
| `404` | Resource not found, or demo endpoint disabled |
| `409` | Report bytes unavailable; sync requested for the upload-only source |
| `413` | Upload larger than the configured byte or page cap |
| `415` | Upload is not multipart, or the file content is not an accepted type |
| `422` | Validation error |
| `429` | Rate limit; honor `Retry-After` |
| `502`/`503` | Supabase Auth/Storage or database dependency unavailable; a hard `DATA_MODE=live` source failure returns `502` after persisting the failed run |

Rate limits are process-local:

- Auth endpoints: `AUTH_RATE_LIMIT_PER_MINUTE` per client IP (default 10).
- Mutating/report endpoints: `MUTATION_RATE_LIMIT_PER_MINUTE` (default 30).
- `GET /api/v1/public/status`: `PUBLIC_RATE_LIMIT_PER_MINUTE` (default 60).
- Disable with `RATE_LIMIT_ENABLED=false` only in local tests.

---

## 5. MCP

Three read-only FastMCP servers are separate from the REST API:
`chowkidar-risk`, `chowkidar-evidence` and `chowkidar-warehouse`. They expose
risks, approvals, evidence, the graph and warehouse statistics, and have no
mutation tools. See [`MCP.md`](MCP.md).
