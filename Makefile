.PHONY: setup services-up services-all services-down migrate seed api web dev demo test e2e lint typecheck fmt evals api-types mcp mcp-http mcp-risk mcp-risk-http mcp-evidence mcp-evidence-http mcp-warehouse mcp-warehouse-http mcp-fetch-smoke mcp-tunnel ollama-pull ollama-pull-all test-local-models test-llamacpp scrape-bulletins docker check reset

setup:
	pnpm install
	cd apps/api && uv sync --extra dev

services-up:
	docker compose -f infra/docker-compose.yml up -d postgres neo4j

services-all:
	docker compose -f infra/docker-compose.yml up -d

services-down:
	docker compose -f infra/docker-compose.yml down

migrate:
	cd apps/api && uv run alembic upgrade head

seed:
	cd apps/api && uv run python -m app.db.seed

api:
	cd apps/api && uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

web:
	pnpm --filter @chowkidar/web dev

dev:
	./scripts/dev.sh

demo:
	docker compose -f infra/docker-compose.yml up -d --wait postgres
	$(MAKE) migrate
	$(MAKE) seed
	./scripts/dev.sh

test:
	cd apps/api && uv run pytest
	pnpm --filter @chowkidar/web test

e2e:
	pnpm --filter @chowkidar/web test:e2e

check: lint typecheck test

lint:
	cd apps/api && uv run ruff check .
	pnpm --filter @chowkidar/web lint

typecheck:
	cd apps/api && uv run pyright
	pnpm --filter @chowkidar/web typecheck

fmt:
	cd apps/api && uv run ruff format .
	pnpm exec prettier --write "**/*.{ts,tsx,js,jsx,json,md,css}"

.PHONY: retrieval-eval refresh-evidence
retrieval-eval:
	cd apps/api && uv run python -m scripts.retrieval_eval

refresh-evidence:
	cd apps/api && uv run python -m scripts.refresh_evidence

# Optional Neo4j graph backend (needs NEO4J_URI/USER/PASSWORD; see docs/GRAPH_RAG.md)
.PHONY: graph-sync graph-parity
graph-sync:
	cd apps/api && uv run python -m scripts.graph_sync

graph-parity:
	cd apps/api && uv run python -m scripts.graph_parity

evals:
	cd apps/api && uv run python -m scripts.run_evals

api-types:
	pnpm --filter @chowkidar/web api:types

mcp:
	cd apps/api && uv run python -m app.mcp.server

# Streamable HTTP transport on http://127.0.0.1:8765/mcp (requires CHOWKIDAR_MCP_HTTP_TOKEN)
mcp-http:
	@test -n "$$CHOWKIDAR_MCP_HTTP_TOKEN" || (echo "Set CHOWKIDAR_MCP_HTTP_TOKEN before starting the HTTP transport" >&2; exit 1)
	cd apps/api && uv run python -m app.mcp.server --transport http

mcp-risk: ; cd apps/api && uv run python -m app.mcp.server
mcp-risk-http: ; cd apps/api && uv run python -m app.mcp.server --transport http --port 8765
mcp-evidence: ; cd apps/api && uv run python -m app.mcp.evidence_server
mcp-evidence-http: ; cd apps/api && uv run python -m app.mcp.evidence_server --transport http --port 8766
mcp-warehouse: ; cd apps/api && uv run python -m app.mcp.warehouse_server
mcp-warehouse-http: ; cd apps/api && uv run python -m app.mcp.warehouse_server --transport http --port 8767

# Third-party Fetch MCP server consumed by the API: real stdio round trip to example.com (network)
mcp-fetch-smoke:
	cd apps/api && RUN_MCP_FETCH_INTEGRATION=1 uv run pytest tests/test_mcp_fetch_client.py -k integration -s

# Publish the local MCP endpoint through a Cloudflare quick tunnel (run `make mcp-http` first)
mcp-tunnel:
	cloudflared tunnel --url http://127.0.0.1:8765

# Pull the local model used when OLLAMA_ENABLED=true (see docs/ENVIRONMENT.md)
OLLAMA_PULL_MODEL ?= qwen2.5:7b
ollama-pull:
	ollama pull $(OLLAMA_PULL_MODEL)

# The four-model local suite (~5 GB total): extraction, structured JSON,
# reasoning/verification and triage. See docs/ENVIRONMENT.md.
OLLAMA_SUITE ?= qwen2.5:3b llama3.2:3b deepseek-r1:1.5b gemma2:2b
ollama-pull-all:
	@for model in $(OLLAMA_SUITE); do ollama pull $$model || exit 1; done

# Smoke-test every suite model against a running `ollama serve` and write a
# benchmark log to docs/benchmarks/. Needs only python3.
test-local-models:
	python3 scripts/smoke_local_models.py --models "$(shell echo $(OLLAMA_SUITE) | tr ' ' ',')"

# Smoke-test a running llama.cpp llama-server (OpenAI-compatible) the same way.
LLAMACPP_URL ?= http://127.0.0.1:8080
LLAMACPP_ALIAS ?= qwen2.5-3b-instruct
test-llamacpp:
	python3 scripts/smoke_local_models.py --runtime llamacpp --base-url $(LLAMACPP_URL) --models $(LLAMACPP_ALIAS)

# Scrape regulatory circulars and compliance bulletins via the web scraper connector
scrape-bulletins:
	cd apps/api && uv run python ../../scripts/scrape_regulatory_bulletins.py --sample

docker:
	docker build -f apps/api/Dockerfile -t chowkidar-api .

reset:
	docker compose -f infra/docker-compose.yml down -v
	docker compose -f infra/docker-compose.yml up -d --wait postgres neo4j
	$(MAKE) migrate
	$(MAKE) seed

.PHONY: preflight reset-hosted
# Read-only readiness check of the hosted pilot (wakes Render first).
preflight:
	python3 scripts/preflight.py $(ARGS)

# Reset the database in DATABASE_URL to the demo baseline and re-link the
# Supabase pilot accounts. Dry run unless ARGS="--yes --confirm-host <host>".
reset-hosted:
	cd apps/api && uv run python -m scripts.reset_hosted $(ARGS)

# --- n8n automation (see docs/AUTOMATION.md) --------------------------------
# The API must run with INTERNAL_API_KEY set; the same key is read from the
# environment or the repo-root .env and handed to n8n as CHOWKIDAR_INTERNAL_KEY.
.PHONY: n8n-import n8n-publish n8n-execute n8n-up n8n-down
N8N_IMAGE ?= n8nio/n8n:3.5.6
N8N_WORKFLOW_ID ?= ChowkidarSync001
N8N_HOST_API_URL ?= http://127.0.0.1:8000
N8N_COMPOSE = docker compose -f infra/docker-compose.yml $(if $(wildcard .env),--env-file .env,)

# Import (or re-import) the workflow JSON with the n8n CLI inside the container.
n8n-import:
	$(N8N_COMPOSE) run --rm --no-deps n8n import:workflow --input=/workflows/stream-sync.json

# Activate the schedule trigger for a running `n8n start` (make n8n-up).
n8n-publish:
	$(N8N_COMPOSE) run --rm --no-deps n8n publish:workflow --id=$(N8N_WORKFLOW_ID)

# Execute the workflow once with host networking, so it reaches an API on the
# host even when a host firewall blocks Docker bridge traffic.
n8n-execute:
	@KEY="$${INTERNAL_API_KEY:-$$(grep -s '^INTERNAL_API_KEY=' .env | cut -d= -f2-)}"; \
	test -n "$$KEY" || { echo "Set INTERNAL_API_KEY (env or .env) first" >&2; exit 1; }; \
	CHOWKIDAR_INTERNAL_KEY="$$KEY" docker run --rm --network host \
	  -v chowkidar_n8ndata:/home/node/.n8n \
	  -e N8N_BLOCK_ENV_ACCESS_IN_NODE=false -e N8N_DIAGNOSTICS_ENABLED=false \
	  -e CHOWKIDAR_API_URL=$(N8N_HOST_API_URL) \
	  -e CHOWKIDAR_PIPELINE_MODE=$${N8N_PIPELINE_MODE:-mock} \
	  -e N8N_NOTIFY_WEBHOOK_URL=$${N8N_NOTIFY_WEBHOOK_URL:-} \
	  -e CHOWKIDAR_INTERNAL_KEY \
	  $(N8N_IMAGE) execute --id=$(N8N_WORKFLOW_ID)

n8n-up:
	$(N8N_COMPOSE) up -d n8n

n8n-down:
	$(N8N_COMPOSE) stop n8n
