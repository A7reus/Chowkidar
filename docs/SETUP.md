# Chowkidar — Local setup

**Supported local path:** Linux/macOS, Node.js 22+ (Node 26 works), pnpm 12+,
Python 3.12+ with `uv`, Docker with Compose.

---

## 1. One-time setup

```bash
git clone https://github.com/A7reus/Chowkidar.git
cd Chowkidar
cp .env.example .env
make setup
```

`make setup` installs the pnpm workspace and the API's `dev` extras with `uv`.

Optional: replace `DEV_JWT_SECRET` and `INTERNAL_API_KEY` in `.env` with random
values:

```bash
openssl rand -hex 32
```

For the default demo you do **not** need Supabase, Neo4j, Gemini, Groq, Sentry,
PostHog, or n8n credentials.

---

## 2. Start the demo

```bash
make demo
```

This starts Postgres, runs migrations, reseeds the demo data, and launches the API
and web app. Open <http://localhost:3000> and choose a demo role.

Equivalent manual path:

```bash
make services-up     # Postgres + optional Neo4j
make migrate
make seed
make api             # terminal 1: http://localhost:8000
make web             # terminal 2: http://localhost:3000
```

Use `make dev` to restart the apps without reseeding. `make seed` resets the
synthetic data to the baseline.

### Seed baseline

```
1 company · 4 users · 8 suppliers · 7 sources · 13 signals
11 obligations · 8 risks (3 critical, 3 high, 1 medium, 1 low)
21 actions · 5 approvals (4 pending) · 12 audit events · 14 evidence chunks
```

The 13 signals cover five streams; the RSS/Atom source and the upload-only
"Uploaded documents" source start empty.

### Demo accounts

| Role | Email |
|---|---|
| Admin | `admin@chowkidar.demo` |
| Analyst | `analyst@chowkidar.demo` |
| Approver | `approver@chowkidar.demo` |
| Viewer | `viewer@chowkidar.demo` |

The login page uses one-click role cards when `AUTH_MODE=dev` and
`DEMO_MODE=true`.

---

## 3. Commands

| Command | Purpose |
|---|---|
| `make setup` | Install API (uv) and web (pnpm) dependencies |
| `make services-up` / `make services-down` | Start Postgres (pgvector) and Neo4j / stop the Compose services |
| `make services-all` | Start every Compose service, including the optional ones |
| `make demo` | Fresh seeded demo (Postgres + migrations + seed + apps) |
| `make dev` | Start API + web without reseeding |
| `make api` / `make web` | Start one app |
| `make migrate` | Apply Alembic migrations |
| `make seed` | Reset synthetic demo data |
| `make test` | API pytest + web Vitest |
| `make e2e` | Playwright smoke (API + web must be running) |
| `make lint` | Ruff + ESLint |
| `make fmt` | Ruff format + Prettier |
| `make typecheck` | Pyright + `tsc` |
| `make check` | Lint + typecheck + unit tests |
| `make evals` | Run the golden set through the database |
| `make retrieval-eval` | Paraphrase-query retrieval eval (MRR@5) |
| `make refresh-evidence` | Fill in missing LLM chunk contexts / re-embed evidence |
| `make graph-sync` / `make graph-parity` | Project the graph into Neo4j / compare Neo4j with the Postgres traversal (optional backend) |
| `make api-types` | Regenerate the web OpenAPI types |
| `make docker` | Build the API image |
| `make reset` | Destroy local volumes and rebuild the database |
| `make preflight` | Read-only readiness checks against the hosted pilot |
| `make reset-hosted` | Reset a hosted database to the demo baseline and re-link pilot accounts; dry run unless `ARGS="--yes --confirm-host <host>"` (see [`RUNBOOK.md` §7](RUNBOOK.md#7-reset-the-demo)) |
| `make mcp` / `make mcp-risk` | Run the `chowkidar-risk` MCP server over stdio |
| `make mcp-http` / `make mcp-risk-http` | Run `chowkidar-risk` over Streamable HTTP on :8765; requires `CHOWKIDAR_MCP_HTTP_TOKEN` |
| `make mcp-evidence` | Run the `chowkidar-evidence` MCP server over stdio |
| `make mcp-evidence-http` | Run `chowkidar-evidence` over Streamable HTTP on :8766 |
| `make mcp-warehouse` | Run the `chowkidar-warehouse` MCP server over stdio |
| `make mcp-warehouse-http` | Run `chowkidar-warehouse` over Streamable HTTP on :8767 |
| `make mcp-fetch-smoke` | Integration test of the third-party Fetch MCP server (network) |
| `make mcp-tunnel` | Optional Cloudflare quick tunnel for the local MCP endpoint (not used for the hosted demo) |
| `make ollama-pull-all` | Pull the 4-model local suite (`qwen2.5:3b`, `llama3.2:3b`, `deepseek-r1:1.5b`, `gemma2:2b`) |
| `make test-local-models` | Smoke-test and benchmark the 4 local models against `ollama serve` |
| `make ollama-pull` | Pull the single default local model (`qwen2.5:7b`; override with `OLLAMA_PULL_MODEL`) |
| `make test-llamacpp` | Smoke-test a running llama.cpp `llama-server` |
| `make n8n-up` / `n8n-import` / `n8n-publish` / `n8n-execute` / `n8n-down` | Local n8n automation (see [`AUTOMATION.md`](AUTOMATION.md)) |
| `make scrape-bulletins` | Scrape regulatory circulars and compliance bulletins via web scraper |

---

## 4. Environment

The default `.env.example` values target Docker Compose:

```dotenv
DATABASE_URL=postgresql+psycopg://chowkidar:chowkidar@localhost:5432/chowkidar
AUTH_MODE=dev
DEMO_MODE=true
LLM_MODE=mock
DATA_MODE=fixture
STORAGE_BACKEND=local
CORS_ORIGINS=http://localhost:3000
NEXT_PUBLIC_API_URL=http://localhost:8000
```

`NEXT_PUBLIC_API_URL` is read by the web app at build/start time. If you change
it, restart the web server. The full variable reference is in
[`ENVIRONMENT.md`](ENVIRONMENT.md).

### Optional: live connectors and hybrid LLM

The default demo is deterministic and needs no external credentials. To exercise
the live path locally, set:

```dotenv
DATA_MODE=hybrid          # try the live connectors, fall back to fixtures
LLM_MODE=hybrid           # try Gemini/Groq, fall back deterministically
GEMINI_API_KEY=<key>      # optional; required for Gemini
GROQ_API_KEY=<key>        # optional; required for Groq
ENABLE_SCHEDULER=false    # true to run the in-process sync job
```

`DATA_MODE=live` is stricter: a connector failure returns `502` and is recorded
as `live_failed`. GDELT's public endpoint is rate-limited to roughly one request
every five seconds; hybrid mode labels a rate-limited run `fixture_fallback` with
`status=degraded`. See [`DATA_SOURCES.md`](DATA_SOURCES.md) and
[`ENVIRONMENT.md`](ENVIRONMENT.md).

---

## 5. Troubleshooting

### API is not reachable / health check fails

```bash
docker compose -f infra/docker-compose.yml ps
curl -s http://localhost:8000/healthz
```

If the database is unavailable, run `make services-up` and `make migrate`.
Postgres must be healthy before the API starts.

### Login page spins or never hydrates

Use **`http://localhost:3000`**, not `http://127.0.0.1:3000`, so the browser
origin matches `CORS_ORIGINS`. Next.js 16 also blocks some cross-origin dev
resources by default; `apps/web/next.config.ts` allows `localhost` and
`127.0.0.1`, but matching origins remains simplest.

If it persists, restart the web server to clear a stale dev cache:

```bash
# stop the web process, then
rm -rf apps/web/.next
pnpm --filter @chowkidar/web dev
```

### CORS error

`CORS_ORIGINS` must match the browser origin exactly: scheme, host, and port, no
trailing slash. Add multiple origins comma-separated. Restart the API after
changing it.

### Database migration fails

```bash
cd apps/api
uv run alembic current
uv run alembic upgrade head
```

If a local volume is half-initialized, `make reset` destroys and recreates it.
Never run `make reset` against a database with data you need.

### Reports download as 409

The report row exists but the bytes are unavailable. This happens when a local
report was written to `/tmp` and the container restarted. Use
`STORAGE_BACKEND=database` for durable reports, or regenerate the report.

### Demo login returns 403 or 404

The deployment is not in demo mode. Confirm `AUTH_MODE=dev` and
`DEMO_MODE=true` in the API environment. Production deployments should use
`AUTH_MODE=supabase` and `DEMO_MODE=false`; see [`PRODUCTION.md`](PRODUCTION.md).

### Production login says “not provisioned”

The Supabase user is authenticated but has no matching row in the local `users`
table, or the row is inactive. Run
`uv run python -m scripts.provision_supabase_users` with the production database
and service-role key, or map the Supabase UUID/email manually.

### `make e2e` fails because the API is down

Playwright starts only the web server. Start Postgres and the API first:

```bash
make services-up
make migrate
make api
# terminal 2
make web
# terminal 3
make e2e
```

---

## 6. Production setup

Do not use the local demo defaults for a production pilot. Follow
[`PRODUCTION.md`](PRODUCTION.md) for Supabase Auth, account provisioning,
durable report storage, rate limits, and the hosted QA matrix.
