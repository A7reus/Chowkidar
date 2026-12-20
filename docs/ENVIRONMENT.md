# Environment reference

Chowkidar is fixture-first. The default local demo uses deterministic agents and
seeded data, so it does **not** need external AI, Supabase, Neo4j, n8n, Sentry,
or PostHog credentials.

The production pilot path is documented in [`PRODUCTION.md`](PRODUCTION.md).
This file is the variable-level reference.

## Minimum local demo

Copy the reference file once:

```bash
cp .env.example .env
```

The defaults work with `infra/docker-compose.yml`. The values that matter are:

| Variable              | Demo value                                                          | Why                                                          |
| --------------------- | ------------------------------------------------------------------- | ------------------------------------------------------------ |
| `DATABASE_URL`        | `postgresql+psycopg://chowkidar:chowkidar@localhost:5432/chowkidar` | API database; must match Compose                             |
| `AUTH_MODE`           | `dev`                                                               | Enables the seeded demo accounts                             |
| `DEMO_MODE`           | `true`                                                              | Keeps the UI in demo mode                                    |
| `DEV_JWT_SECRET`      | a random value                                                      | Signs demo tokens; replace `change-me`                       |
| `LLM_MODE`            | `mock`                                                              | Deterministic LangGraph path; fastest and most reliable demo |
| `DATA_MODE`           | `fixture`                                                           | Fixture replay by default; `hybrid` enables live connectors with fallback |
| `CORS_ORIGINS`        | `http://localhost:3000`                                             | Browser origin allowed by the API                            |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000`                                             | Web app API base URL                                         |
| `STORAGE_BACKEND`     | `local`                                                             | Local report files; use `database` for durable reports       |

Generate a demo secret with:

```bash
openssl rand -hex 32
```

No other variables are required for the normal demo. `TEST_DATABASE_URL` is
reserved: it is defined in `app/core/config.py` and `.env.example`, but no code
reads it today (pytest uses `DATABASE_URL`).

### Application settings

| Variable | Default | Read by |
|---|---|---|
| `APP_ENV` | `development` | Sentry environment, the production report-storage default (see [Report storage](#report-storage)), and the webhook URL policy (`http`/loopback only in `development`) |
| `APP_NAME` | `Chowkidar` | App name in `/healthz`, `/api/v1/meta`, `/api/v1/public/status` and the startup log |
| `API_URL` | `http://localhost:8000` | Reserved; the API does not read it. `scripts/preflight.py` reads `API_URL` from the environment as its target |
| `WEB_URL` | `http://localhost:3000` | Canonical web origin; used for links in outbound webhook payloads |
| `LOG_LEVEL` | `INFO` | Python logging level of the API |

### Frontend environment

The web client reads `NEXT_PUBLIC_API_URL`
(`apps/web/src/lib/api/client.ts`) and `NEXT_PUBLIC_SITE_URL`
(`apps/web/src/app/layout.tsx`, the canonical site URL used as `metadataBase`
for page metadata). `NEXT_PUBLIC_SENTRY_DSN` and `NEXT_PUBLIC_POSTHOG_KEY` in
`.env.example` are reserved; no web code reads them. Next.js loads environment files from
`apps/web/`, not the repository root. The localhost default means no web env file
is needed. If the API is on another origin, set it in the shell or in
`apps/web/.env.local`:

```bash
NEXT_PUBLIC_API_URL=https://api.example.com pnpm --filter @chowkidar/web dev
```

Use **`localhost`**, not `127.0.0.1`, in the browser so the origin matches the
default `CORS_ORIGINS`. The Next.js dev server also blocks some cross-origin dev
resources when the browser host differs from the server host; `next.config.ts`
allows `localhost` and `127.0.0.1`, but matching origins is still simpler.
`NEXT_PUBLIC_AUTH_MODE` and `NEXT_PUBLIC_DEMO_MODE` were removed because the
login page now asks the API for `/api/v1/auth/config`.

## Authentication modes

| Mode | `AUTH_MODE` | `DEMO_MODE` | Behavior |
|---|---|---|---|
| Local demo | `dev` | `true` | One-click seeded role cards; demo tokens signed with `DEV_JWT_SECRET`. |
| Production pilot | `supabase` | `false` | Email/password login through the API's Supabase Auth proxy. Demo endpoints return `403`/`404`; the local `users` table authorizes roles. |
| Misconfigured | `dev` | `false` | No login method; protected endpoints reject requests. Do not deploy this state. |

`DEMO_MODE=true` with `AUTH_MODE=supabase` does not enable demo access; both
conditions are required. `/auth/config` is public so the login page can choose
the correct form without exposing keys.

### Production auth variables

| Variable | Required | Purpose |
|---|---|---|
| `SUPABASE_URL` | yes | Project URL; used for the Auth proxy, JWKS verification, and Storage |
| `SUPABASE_ANON_KEY` | yes | Public Auth key used only server-side for password/refresh grants; accepts a legacy anon JWT or an `sb_publishable_*` key |
| `SUPABASE_SERVICE_ROLE_KEY` | for provisioning/Storage | Admin user provisioning and private bucket uploads; accepts a legacy `service_role` JWT or an `sb_secret_*` key; never send to the browser |
| `SUPABASE_JWT_SECRET` | only for legacy HS256 projects | Shared JWT secret used to verify legacy access tokens; leave blank for asymmetric JWKS projects |
| `SUPABASE_JWT_AUDIENCE` | no | Default `authenticated` |
| `SUPABASE_AUTH_TIMEOUT_SECONDS` | no | Default `15`; upstream Auth timeout |
| `DEV_JWT_SECRET` | no in Supabase mode | Still set a random value to avoid an unsafe dev fallback |

The API verifies Supabase access tokens against the project JWKS and then maps
the verified `sub` (or email) to the local `users` row. The local row is the
source of truth for `role`, `name`, and `is_active`.

## Report storage

| `STORAGE_BACKEND` | Where bytes live | Use |
|---|---|---|
| `local` | `REPORT_STORAGE_DIR` on the API filesystem | Default offline demo; ephemeral on Render Free |
| `database` | `report_runs.content` (Postgres `bytea`) | Durable without object storage; recommended first hosted cutover |
| `supabase` | Private Supabase Storage bucket | Durable object storage; falls back to Postgres if upload/bucket creation fails |

On `APP_ENV=production`, if `STORAGE_BACKEND` is **unset**, the API defaults to
`database` so reports survive a Render restart. Set it explicitly to `local` or
`supabase` to override. Development defaults to `local` unless the variable is
set.

Optional `REPORT_STORAGE_BUCKET` defaults to `chowkidar-reports` for the API's
Supabase Storage backend. `SUPABASE_STORAGE_BUCKET` is reserved; not read by the
current code (uploaded documents are parsed in memory and not stored), and it is
not the report bucket. Downloads always go through
the authenticated API; buckets should remain private.

Report rows record `storage_backend`, `content_sha256`, and `size_bytes`. The
download response includes an ETag and `Cache-Control: private, no-store`.

## Rate limits

| Variable | Default | Applies to |
|---|---|---|
| `RATE_LIMIT_ENABLED` | `true` | All configured limits |
| `AUTH_RATE_LIMIT_PER_MINUTE` | `10` | Login, refresh, demo login (per client IP) |
| `MUTATION_RATE_LIMIT_PER_MINUTE` | `30` | Pipeline, source sync, approvals, evals, report generation/download |

Limits are process-local. Render Free runs one API instance; a multi-instance
deployment needs a shared store. Clients receive `429` with `Retry-After`.

## LLM modes and live providers

`LLM_MODE` accepts:

| Mode | Behavior |
|---|---|
| `mock` | Deterministic extractor/mapper/remediation; no network call. Default and safest demo. |
| `hybrid` | Try a live provider through LiteLLM; on failure, continue deterministically and record the fallback. |
| `live` | Require the live path; a provider failure raises `LLMUnavailable` and the pipeline records the error. |

`/healthz` exposes `llm_mode` and `llm_live_ready`; `llm_live_ready` is true only
when the mode is `live` or `hybrid` and at least one provider is usable: a Gemini
or Groq key, or a local runtime (`OLLAMA_ENABLED=true` or
`LLAMACPP_ENABLED=true`). With `LLM_LOCAL_ONLY=true`, only the local runtimes
(Ollama or llama.cpp) count. Providers without a key (or a local runtime while disabled) are skipped instead of
being tried and failing.

| Variable                          | Required             | Purpose                                       |
| --------------------------------- | -------------------- | --------------------------------------------- |
| `GROQ_API_KEY`                    | yes for Groq calls   | Classification and fallback                   |
| `GEMINI_API_KEY`                  | yes for Gemini calls | Default extraction, verification, and reports |
| `GEMINI_FLASH_MODEL`              | no                   | Default `gemini/gemini-3.5-flash`             |
| `GEMINI_PRO_MODEL`                | no                   | Default `gemini/gemini-3.5-flash`             |
| `GROQ_MODEL`                      | no                   | Default `groq/openai/gpt-oss-120b`            |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | no                   | Local runtime endpoint and model              |
| `OLLAMA_EXTRACTION_MODEL`         | no                   | Local model for extraction; empty uses `OLLAMA_MODEL` |
| `OLLAMA_REASONING_MODEL`          | no                   | Local model for verification/reports; empty uses `OLLAMA_MODEL` |
| `OLLAMA_TRIAGE_MODEL`             | no                   | Local model for rationale/classification; empty uses `OLLAMA_MODEL` |
| `OLLAMA_MODEL_SUITE`              | no                   | Comma-separated local suite shown in `/api/v1/meta` and smoke-tested |
| `OLLAMA_ENABLED`                  | no                   | `true` adds Ollama to the chain; default `false` |
| `LLM_PREFER_LOCAL`                | no                   | `true` tries Ollama first; configured cloud providers remain fallback |
| `LLAMACPP_ENABLED`                | no                   | `true` adds llama.cpp's `llama-server` as a second local runtime; default `false` |
| `LLAMACPP_BASE_URL`               | no                   | OpenAI-compatible endpoint; default `http://127.0.0.1:8080/v1` |
| `LLAMACPP_MODEL`                  | no                   | `llamacpp/<alias>` matching the server's `--alias`; default `llamacpp/qwen2.5-3b-instruct` |
| `LLM_LOCAL_ONLY`                  | no                   | `true` allows only local runtimes and requires `OLLAMA_ENABLED` or `LLAMACPP_ENABLED` |
| `LLM_TIMEOUT_SECONDS`             | no                   | Per-provider timeout; default `25`            |
| `LLM_PROVIDER_COOLDOWN_SECONDS`   | no                   | Cooldown after a provider failure; default `90` |

The default chain tries Gemini 3.5 Flash, then Groq, then Ollama when
`OLLAMA_ENABLED=true`. Verification and report calls use the Gemini Pro slot
first (also 3.5 Flash by default). If a
provider is slow or quota-limited, lower `LLM_TIMEOUT_SECONDS` or make Groq the
primary model for every purpose:

```dotenv
LLM_MODE=hybrid
GROQ_API_KEY=<your-key>
GEMINI_FLASH_MODEL=groq/openai/gpt-oss-120b
GEMINI_PRO_MODEL=groq/openai/gpt-oss-120b
GROQ_MODEL=groq/openai/gpt-oss-120b
LLM_TIMEOUT_SECONDS=20
```

Local inference has two levels. Start Ollama and pull a model first:

```bash
ollama serve &                 # in another terminal
make ollama-pull               # qwen2.5:7b by default; OLLAMA_PULL_MODEL=qwen2.5:3b for the smoke-tested size
```

Ollama-first with configured cloud providers as fallback:

```dotenv
LLM_MODE=hybrid
OLLAMA_ENABLED=true
LLM_PREFER_LOCAL=true
OLLAMA_MODEL=ollama/qwen2.5:7b
```

Hard local-only mode (no cloud provider is used, even when keys are present):

```dotenv
LLM_MODE=hybrid
OLLAMA_ENABLED=true
LLM_LOCAL_ONLY=true
OLLAMA_MODEL=ollama/qwen2.5:7b
```

`/api/v1/meta` reports `llm_local_enabled`, `llm_prefer_local`, and
`llm_local_only`. The local smoke used cached `qwen2.5:3b`, not the default
`qwen2.5:7b`; only claim a model/size that a pipeline run actually used.

### Multi-model local suite

Each agent role can use its own local model. Unset roles fall back to
`OLLAMA_MODEL`, so a single-model setup is unchanged. When a local model fails
(for example, it was not pulled), only that model cools down and the call moves
to the next model in the suite before any cloud provider.

```bash
make ollama-pull-all           # qwen2.5:3b, llama3.2:3b, deepseek-r1:1.5b, gemma2:2b (~5 GB)
make test-local-models         # needs `ollama serve`; writes docs/benchmarks/local_models_<date>.md
```

```dotenv
LLM_MODE=hybrid
OLLAMA_ENABLED=true
LLM_LOCAL_ONLY=true
OLLAMA_MODEL=ollama/qwen2.5:3b
OLLAMA_EXTRACTION_MODEL=ollama/llama3.2:3b
OLLAMA_REASONING_MODEL=ollama/deepseek-r1:1.5b
OLLAMA_TRIAGE_MODEL=ollama/gemma2:2b
```

| Agent purpose | Local role | Suite model |
|---|---|---|
| `extraction` | extraction | `llama3.2:3b` (structured JSON) |
| `verification`, `report` | reasoning | `deepseek-r1:1.5b` (`<think>` blocks are stripped before JSON parsing; length kept in `metadata.reasoning_chars`) |
| `rationale`, `classification` | triage | `gemma2:2b` |
| default / fallback | - | `qwen2.5:3b` |

### llama.cpp (second local runtime)

`llama-server` from [llama.cpp](https://github.com/ggml-org/llama.cpp) exposes an
OpenAI-compatible API. Chowkidar routes `llamacpp/<alias>` models through
LiteLLM's `openai/` provider with `LLAMACPP_BASE_URL`, so the same prompts,
JSON mode, PII redaction, cooldowns and verifier apply. llama-server serves one
model, so with Ollama disabled every agent role uses it; with both runtimes on,
it is the last local fallback after the Ollama suite.

Ollama already stores GGUF files, so the same weights can be served by both:

```bash
# Prebuilt binaries: https://github.com/ggml-org/llama.cpp/releases (…-bin-ubuntu-x64.tar.gz)
llama-server -m <path-to-qwen2.5-3b-instruct.gguf> --alias qwen2.5-3b-instruct \
  --host 127.0.0.1 --port 8089 -c 8192 --jinja
make test-llamacpp LLAMACPP_URL=http://127.0.0.1:8089   # writes docs/benchmarks/local_models_llamacpp_<date>.md
```

```dotenv
LLM_MODE=hybrid
LLAMACPP_ENABLED=true
LLAMACPP_BASE_URL=http://127.0.0.1:8089/v1
LLAMACPP_MODEL=llamacpp/qwen2.5-3b-instruct
LLM_LOCAL_ONLY=true
```

`/api/v1/meta` reports `llm_local_runtimes` (`ollama`, `llama.cpp`). As with Ollama,
the runtime counts as run only once its benchmark log is committed.

`/api/v1/meta` also reports `llm_local_models` (the configured suite) and
`llm_local_routing` (role to model). These show configuration only. A model
counts as run only when `make test-local-models` passed for it and the log in
`docs/benchmarks/` is committed.

Model routing is prefix-based, so a `groq/...` value uses `GROQ_API_KEY` even
when it is assigned to a `GEMINI_*` variable. The model's output still passes
through the deterministic verifier and human approval flow. A 90-second
per-provider cooldown prevents repeated 25-second timeouts after a failure.

For the stage, `LLM_MODE=mock` remains the recommended local path: it is fast,
has no network dependency, and produces the same seeded result every time.
Local hybrid runs succeeded with Gemini 3.5 Flash and Groq. Gemini/Groq keys are
set in the gitignored local `.env` (mode `600`) and in Render; never commit them.
The hosted service runs `LLM_MODE=hybrid` and reports `llm_live_ready=true`. A
hosted `mode=live` pipeline run on 2026-10-27 produced a model-generated
rationale with confidence `0.96`, 0 errors, and 1 verified risk. Deterministic
fallback remains available when a provider fails.

## Data modes and connectors

`DATA_MODE` accepts:

| Mode | Behavior |
|---|---|
| `fixture` | Replay the local fixture; label the run `fixture`. |
| `hybrid` | Try the live connector; on failure, replay the fixture and label the run `fixture_fallback` with `status=degraded`. |
| `live` | Try the live connector; on failure, record `live_failed` and return `502`. |

Live connectors and scrapers are implemented for `gdelt`, `federal_register`, `rss` (RSS 2.0, RSS 1.0 and Atom feeds), and `web_scraper` (DOM table/card parsing and Playwright headless browser). Bangladesh Bank, EUR-Lex and DHS/UFLPA pages are read by the `web_scraper` connector; when a page cannot be read or parsed it returns built-in sample bulletins labelled `fixture_fallback` (hybrid) or `live_failed` (live), never `live`. On the hosted pilot EUR-Lex currently falls back (see [`LIMITATIONS.md`](LIMITATIONS.md#2-data-and-connectors)). The GDELT public endpoint is rate-limited to roughly one request every five seconds and may return `429` with an HTML body; the connector retries once, then hybrid mode falls back.

| Variable | Default | Purpose |
|---|---|---|
| `LIVE_CONNECTOR_TIMEOUT_SECONDS` | `25` | Per-request connector timeout |
| `LIVE_CONNECTOR_MAX_RECORDS` | `10` | Maximum records requested per connector |
| `LIVE_CONNECTOR_USER_AGENT` | `Chowkidar/0.1 (compliance-risk pilot; +https://github.com/A7reus/Chowkidar)` | Polite user agent |
| `RSS_FEED_URLS` | empty | Comma-separated feed URLs that replace the seeded feed list of the RSS source. Empty uses the seeded feeds |
| `RSS_MAX_ITEMS_PER_FEED` | `5` | Newest entries taken from each feed per sync (1–50); the source's `connector_config.max_items_per_feed` wins when set |
| `RSS_MAX_BYTES` | `2097152` | Byte cap per feed response |
| `SUPPLIER_IMPORT_MAX_BYTES` | `1048576` | Byte cap for a supplier CSV/XLSX upload |
| `SUPPLIER_IMPORT_MAX_ROWS` | `1000` | Row cap per supplier import |
| `DOCUMENT_UPLOAD_MAX_BYTES` | `10485760` | Byte cap for an uploaded document |
| `DOCUMENT_UPLOAD_MAX_PAGES` | `200` | Page cap for an uploaded PDF |
| `DOCUMENT_UPLOAD_MAX_CHARS` | `100000` | Extracted text kept per document; longer text is truncated and flagged |
| `ENABLE_SCHEDULER` | `false` | Start the in-process APScheduler job |
| `SCHEDULER_INTERVAL_MINUTES` | `60` | Sync interval |
| `SCHEDULER_RUN_ON_START` | `false` | Run once at startup |
| `PIPELINE_MAX_SIGNALS` | `20` | Pipeline bound in fixture/mock mode |
| `PIPELINE_LIVE_MAX_SIGNALS` | `6` | Smaller pipeline bound for slower live runs |
| `PIPELINE_MAX_REPAIR_ATTEMPTS` | `1` | Bounded evidence-repair cycles (0–3) |
| `PIPELINE_STREAM_HEARTBEAT_SECONDS` | `15` | SSE keep-alive comment interval for `GET /pipeline/runs/{id}/events` |
| `PIPELINE_NODE_DELAY_MS` | `0` | Pause after each pipeline node. Local demos and screenshots only; keep `0` when hosted |
| `PUBLIC_STATUS_CACHE_SECONDS` | `30` | In-process cache TTL for `GET /api/v1/public/status` |
| `PUBLIC_RATE_LIMIT_PER_MINUTE` | `60` | Per-client limit for the public status endpoint |

RSS feed entries skip the per-document LLM chunk context
(`RAG_CONTEXTUAL_MODE=llm`) because they are short and arrive in volume; this
keeps a feed sync from spending the free-tier model quota. Uploaded documents
still get one context call per document.

The in-process scheduler is the default ingestion path and needs no extra
infrastructure. A self-hosted n8n workflow can drive the same sync and pipeline
services through the internal API instead; see [`AUTOMATION.md`](AUTOMATION.md).
The hosted pilot does not run n8n. With `SCHEDULER_RUN_ON_START=false`, omit `next_run_time`
entirely so the interval trigger arms normally; an explicit `None` pauses the
job. Use `scheduler_next_run_at` in `/healthz` or `/api/v1/meta` to confirm the
job is armed.

## Optional integrations

None of these are needed for the demo:

| Variables | Status |
|---|---|
| `GRAPH_BACKEND` | `postgres` (default; the hosted pilot) or `neo4j`. With `neo4j`, Graph RAG multi-hop traversal runs as Cypher and `/api/v1/graph` reads the Neo4j projection; on any Neo4j failure the API falls back to Postgres and reports the backend it actually used (`graph_backend` in search responses, `backend` in `/api/v1/graph`, `graph_backend_last_used` in `/api/v1/meta`). See [GRAPH_RAG.md](GRAPH_RAG.md#optional-neo4j-backend) |
| `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`, `NEO4J_DATABASE` | Neo4j connection for `make graph-sync` and `GRAPH_BACKEND=neo4j`. Empty `NEO4J_URI` (the code default) means Neo4j is not configured. `.env.example` matches the `neo4j` service in `infra/docker-compose.yml` |
| `NEO4J_CONNECT_TIMEOUT_SECONDS`, `NEO4J_RETRY_COOLDOWN_SECONDS` | Default `3` and `30`. After a connection failure the API skips Neo4j for the cooldown instead of waiting for the timeout on every request |
| `GRAPH_SYNC_AFTER_PIPELINE` | Default `true`. With `GRAPH_BACKEND=neo4j`, refresh the Neo4j projection in a background task after each `POST /api/v1/pipeline/run` |
| `INTERNAL_API_KEY` | Enables `/api/v1/internal/*` for automation (n8n). Empty or the example placeholder keeps the routes disabled (`404`). Compared in constant time against `X-Internal-Key` |
| `N8N_API_URL` | Reserved; the API does not call n8n |
| `N8N_CHOWKIDAR_API_URL`, `N8N_PIPELINE_MODE`, `N8N_NOTIFY_WEBHOOK_URL` | Compose and Makefile only: where the n8n container reaches the API (default `http://host.docker.internal:8000`), the pipeline mode the workflow requests (default `mock`), and an optional URL the workflow posts its summary to |
| `WEBHOOK_URLS` | Comma-separated outbound webhook targets. Empty means off. `https` only, with no private, link-local or reserved addresses; `http` and loopback are accepted only when `APP_ENV=development` |
| `WEBHOOK_SECRET` | HMAC-SHA256 signing key for `X-Chowkidar-Signature`. Strongly recommended; without it deliveries are unsigned |
| `WEBHOOK_TIMEOUT_SECONDS`, `WEBHOOK_MAX_ATTEMPTS` | Per-attempt timeout (default 5 s, max 30) and attempts including the first (default 3, max 5) |
| `ENABLE_SCHEDULER`, `SCHEDULER_INTERVAL_MINUTES`, `SCHEDULER_RUN_ON_START` | In-process scheduler; the supported ingestion path |
| `SENTRY_DSN` | Optional API error reporting |
| `POSTHOG_KEY`, `POSTHOG_HOST`, `NEXT_PUBLIC_POSTHOG_KEY`, `NEXT_PUBLIC_SENTRY_DSN` | Reserved; not read by the current code |
| `PHOENIX_ENABLED`, `PHOENIX_COLLECTOR_ENDPOINT` | Reserved; not read by the current code (no tracing is wired) |
| `EMBEDDING_MODE` | `mock` (hash vectors, offline), `live` (local BGE-M3 + reranker; FlagEmbedding not installed by default), or `api` (hosted model via LiteLLM; hosted pilot uses this). Search reports the backend that actually answered (`api`, `live`, or `mock` on fallback) |
| `EMBEDDING_API_MODEL`, `EMBEDDING_DIM` | Default `gemini/gemini-embedding-001` truncated to 1024 dimensions to match the pgvector column; vectors are L2-normalised. Uses `GEMINI_API_KEY` |
| `EMBEDDING_API_BATCH_SIZE` | Default `32`. Texts sent per embedding call in `EMBEDDING_MODE=api` |
| `EMBEDDING_MODEL`, `RERANKER_MODEL` | BGE-M3 / BGE reranker for `EMBEDDING_MODE=live`. In `api` mode reranking blends query–chunk cosine similarity (0.6) with lexical overlap (0.4) |
| `RAG_CONTEXTUAL_MODE` | `template` prepends document, jurisdiction, and section; `llm` adds a model-written situating context per chunk, one call per document, before embedding and full-text indexing. Failures keep the template and record `contextual_fallback` |
| `RAG_CONTEXT_TIMEOUT_SECONDS` | Per-call timeout for context generation (default 60) |
| `RAG_SEMANTIC_CHUNKING`, `RAG_SEMANTIC_BREAKPOINT_PERCENTILE` | Inside each legal section, split where adjacent-sentence embedding distance exceeds this percentile; sections no longer than the chunk size stay whole |
| `REPORT_STORAGE_DIR` | Report directory, used only by `STORAGE_BACKEND=local` |
| `LOCAL_STORAGE_DIR`, `UPLOAD_STORAGE_DIR` | Reserved; not read by the current code (uploads are parsed in memory; the original file is not kept) |
| `WAREHOUSE_PATH`, `WAREHOUSE_EXPORT_DIR`, `WAREHOUSE_SYNC_TTL_SECONDS`, `WAREHOUSE_MAX_ROWS`, `WAREHOUSE_QUERY_TIMEOUT_SECONDS` | In-process DuckDB analytical warehouse configuration; defaults to in-memory |
| `CHOWKIDAR_API_URL`, `CHOWKIDAR_DEMO_ROLE`, `CHOWKIDAR_MCP_TOKEN` | REST API base URL, demo role and optional static bearer token used by the three read-only MCP servers (`chowkidar-risk`, `chowkidar-evidence`, `chowkidar-warehouse`), which all call the REST API |
| `CHOWKIDAR_MCP_HTTP_TOKEN`, `CHOWKIDAR_MCP_HOST` | HTTP/SSE transport for all three read-only MCP servers (`chowkidar-risk`, `chowkidar-evidence`, `chowkidar-warehouse`); the token is required by default; host default `127.0.0.1` |
| `CHOWKIDAR_MCP_PORT`, `CHOWKIDAR_MCP_EVIDENCE_PORT`, `CHOWKIDAR_MCP_WAREHOUSE_PORT` | HTTP/SSE ports: `8765` (risk), `8766` (evidence), `8767` (warehouse) |
| `MCP_FETCH_ENABLED`, `MCP_FETCH_TIMEOUT_SECONDS`, `MCP_FETCH_MAX_CHARS` | Third-party Fetch MCP server that the API consumes as a client (see below) |

### Fetch MCP client (third-party MCP server)

The API can act as an MCP client of the official Fetch reference server
(`mcp-server-fetch`), which it spawns over stdio as `python -m mcp_server_fetch`.
It is used only by `POST /api/v1/signals/{signal_id}/enrich` (analyst or admin).
See [MCP.md](MCP.md#mcp-servers-we-use-third-party).

| Variable | Default | Purpose |
|---|---|---|
| `MCP_FETCH_ENABLED` | `false` | Opt-in switch. When `false` the enrich endpoint returns `409` and nothing is spawned |
| `MCP_FETCH_TIMEOUT_SECONDS` | `20` | Hard wall-clock limit for the whole MCP session (spawn, handshake, tool call). Also passed to the server as `--timeout-ms`. Range: above 0, up to 120 |
| `MCP_FETCH_MAX_CHARS` | `20000` | Maximum characters requested from the `fetch` tool and stored. Range: 500 to 200000 |

The server's outbound requests use `LIVE_CONNECTOR_USER_AGENT`.

## Quick check

```bash
curl -s http://localhost:8000/healthz
```

The demo response should report `"auth_mode":"dev"`, `"demo_mode":true`,
`"llm_mode":"mock"`, `"data_mode":"fixture"`, and `"database":"ok"`. A production
pilot should report `"auth_mode":"supabase"` and `"demo_mode":false`.

## Secrets

`.env` is gitignored. `.env.example` is tracked and must contain only
placeholders. The Supabase service-role key, database password, provider keys,
and generated pilot passwords must never be committed, pasted into the
submission form, or included in screenshots. Generated pilot credentials are
written to `docs/private/supabase-credentials.local.md`, which is gitignored.
