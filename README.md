# Chowkidar — See the risk. Approve the fix.

**Compliance risk intelligence for export supply chains.**

Chowkidar watches regulatory, sanctions and news streams. It keeps only the signals that matter to *this* company, maps each one to its obligations, suppliers and controls, and produces a ranked, evidence-backed risk register. Every finding comes with draft remediation and a human approval gate.

| | |
|---|---|
| **Event** | International AI Builders Congress 2026 · Track: Idea to Unicorn |
| **Domain / challenge** | JusticeSphere AI · Risk Sentinel |
| **Team** | JU_StackMind |
| **Live pilot** | <https://ch0wkidar.netlify.app/> (Supabase email/password; fallback <https://chowkidar-wheat.vercel.app/>) |
| **Public docs** | <https://ch0wkidar.netlify.app/docs> (no login; live status from `GET /api/v1/public/status`) |
| **API** | <https://chowkidar-api.onrender.com/docs> · [`/healthz`](https://chowkidar-api.onrender.com/healthz) |
| **Video** | [2:41 captioned finals walkthrough](docs/assets/demo-walkthrough.mp4) |

> Chowkidar provides compliance risk intelligence, not legal advice. Every finding is a reviewable signal, not a legal determination, and a named human approves every material action.

| Dashboard | Risk detail |
|---|---|
| ![Dashboard](docs/assets/01-dashboard.png) | ![Risk detail](docs/assets/03-risk-detail.png) |

| Supply-chain graph | Evaluations |
|---|---|
| ![Supply-chain graph](docs/assets/04-graph.png) | ![Evaluations](docs/assets/06-evals.png) |

More views: [signals](docs/assets/02-signals.png) · [search](docs/assets/05-search.png) · [approvals](docs/assets/07-approvals.png) · [audit](docs/assets/08-audit.png) · [lineage](docs/assets/09-lineage.png) · [login](docs/assets/00-login.png)

---

## The problem

A Bangladeshi garment exporter selling to the EU and the US must now answer to the EU CSDDD and forced-labour ban, the US UFLPA and Entity List, Bangladesh Bank export-proceeds rules, and day-to-day supplier, port and factory events. Most of these exporters have no in-house counsel. Large compliance suites are priced and built for the buyers, not the factories that have to produce the evidence.

## What Chowkidar does

1. **Watches** regulatory and news streams: the live US Federal Register API and GDELT; EUR-Lex, DHS UFLPA and Bangladesh Bank pages, read by a DOM and Playwright web scraper; and seven public government RSS/Atom feeds. Analysts can also upload a document (PDF, TXT, Markdown, HTML) or import a supplier registry (CSV/XLSX).
2. **Triages** every new signal against the company profile (sector, geography, named suppliers, trade countries, obligations). Off-profile documents such as controlled substances or another country's sanctions programme are set aside with stated reasons, so they don't flood the register.
3. **Extracts, maps and scores** each relevant signal with a LangGraph agent pipeline into a cited obligation and a risk. The score is transparent: `((severity×0.40 + likelihood×0.35 + exposure×0.25)/4)×100`.
4. **Verifies** that every quote appears verbatim in its source, with a bounded evidence-repair loop.
5. **Drafts remediation** with owners and due dates, and routes it to a **human approver**. Every decision is written to a SHA-256 hash-chained audit log.
6. **Reports** a board-ready PDF, JSON or Markdown audit pack, with end-to-end lineage from source to risk to approval.

The demo follows **Padma Apparel Ltd.**, a fictional ready-made-garment exporter in Gazipur, Bangladesh, selling to an EU buyer and a US buyer under a CSDDD and UFLPA scenario.

---

## New since the preliminary round

| Change | Why it matters | PR |
|---|---|---|
| **Relevance triage** before extraction: weighted rules over the company profile, with a model review of borderline cases in live mode | The live Federal Register feed had turned cut-flower and controlled-substance rules into "high" risks. These are now set aside, with the reasons recorded on the signal and in the audit log | [#7](https://github.com/A7reus/Chowkidar/pull/7) |
| **Product as an MCP client** of the official Fetch MCP server (stdio), with an SSRF guard, opt-in flag and audit trail | Analysts can enrich a signal with its full source page; the cited `raw_text` is never overwritten | [#8](https://github.com/A7reus/Chowkidar/pull/8) |
| **Contextual retrieval** (Anthropic-style, one model call per document), **semantic chunking** inside legal sections, and **hosted Gemini embeddings** | Paraphrase retrieval MRR@5 rose from **0.667 to 1.000** on the seeded corpus (`make retrieval-eval`) | [#9](https://github.com/A7reus/Chowkidar/pull/9) |
| **Pre-demo preflight** with about 25 read-only checks of the live pilot, plus a **safe hosted reset** that keeps Supabase logins working | Live-demo reliability | [#10](https://github.com/A7reus/Chowkidar/pull/10) |
| **llama.cpp** `llama-server` as a second local runtime (`LLAMACPP_ENABLED`) | A no-cloud path that does not depend on Ollama. Routing is unit-tested; no llama.cpp benchmark has been recorded yet | [#13](https://github.com/A7reus/Chowkidar/pull/13) |
| `CLAUDE.md` and a project `.mcp.json` that registers the three Chowkidar MCP servers and the official Fetch server | Any MCP host can load them; Claude Code was used as the host for all four | [#14](https://github.com/A7reus/Chowkidar/pull/14) |
| **Security headers and CSP**, translated error pages, per-page titles, Next.js 16.4.6 | Patched framework advisories; `pnpm audit --prod` reported no known vulnerabilities at merge | [#15](https://github.com/A7reus/Chowkidar/pull/15) |
| **Warehouse anomaly detection** (z-score/Poisson signal spikes, risk-score IQR outliers, HHI supplier concentration), a **D3 risk heat-map and supplier treemap** on the dashboard, and a third MCP server, **`chowkidar-warehouse`** (6 read-only tools) | Statistics that state their thresholds, not just counts | [#16](https://github.com/A7reus/Chowkidar/pull/16) |
| **Signed outbound webhooks** (HMAC-SHA256) and key-protected `/api/v1/internal` routes, driven by an **n8n workflow** that was executed locally with the n8n CLI | Alerts to Slack, Teams or any HTTPS receiver, and an external-scheduler option ([guide](docs/AUTOMATION.md)) | [#17](https://github.com/A7reus/Chowkidar/pull/17) |
| **RSS/Atom connector** (7 government feeds), **supplier CSV/XLSX import** and **document upload** (PDF/TXT/MD/HTML) | Bulk supplier onboarding and a company's own documents as evidence | [#18](https://github.com/A7reus/Chowkidar/pull/18) |
| Optional **Neo4j graph backend**: projection sync, Cypher traversal, Postgres fallback | 24/24 traversal parity with Postgres locally; the hosted pilot stays on Postgres | [#19](https://github.com/A7reus/Chowkidar/pull/19) |
| **Bengali translation** of nearly all UI text, with Bengali dates | Usable by Bangla-first compliance staff | [#20](https://github.com/A7reus/Chowkidar/pull/20), [#23](https://github.com/A7reus/Chowkidar/pull/23) |
| Web-scraper sample bulletins are **never reported as a live sync** | Honest source labels | [#22](https://github.com/A7reus/Chowkidar/pull/22) |
| **Public `/docs` page** with live system status, and **live pipeline progress over Server-Sent Events** | Judges can read how the system works and watch it run | [#21](https://github.com/A7reus/Chowkidar/pull/21) |

---

## AI-native stack

| Layer | What we use | Status |
|---|---|---|
| Orchestration | **LangGraph**: ingest → **triage** → extract → map → score → remediate → verify → conditional repair → persist | Built, deployed |
| Cloud LLMs | LiteLLM routing: Gemini 3.5 Flash → Groq `gpt-oss-120b`; hybrid mode with a deterministic fallback | Hosted-verified (`llm_live_ready=true`) |
| Local LLMs | **Ollama**: `qwen2.5:3b`, `llama3.2:3b`, `deepseek-r1:1.5b`, `gemma2:2b`, routed by role (extraction, reasoning, triage); **llama.cpp** `llama-server` as a second runtime; `LLM_LOCAL_ONLY` mode | Ollama suite benchmarked 4/4 ([log](docs/benchmarks/local_models_20261120_0751.md)); `qwen2.5:3b` wrote 6 of the 14 evidence contexts. llama.cpp routing is unit-tested; no llama.cpp benchmark recorded yet |
| RAG | pgvector + Postgres FTS, RRF fusion and rerank. **Contextual retrieval** with LLM-written chunk context. **Structure-aware + semantic chunking**. **Graph RAG** with multi-hop entity traversal ([docs](docs/GRAPH_RAG.md)) | Built and tested |
| Graph backend | Postgres by default; optional **Neo4j** (`GRAPH_BACKEND=neo4j`) with projection sync and Cypher traversal, falling back to Postgres | Neo4j verified locally (24/24 parity, `make graph-parity`); the hosted pilot runs on Postgres |
| Embeddings | `gemini-embedding-001` at 1024 dimensions (hosted), BGE-M3 (local), deterministic hash (offline) | Built; the search badge shows which one answered |
| MCP built | Three read-only servers: `chowkidar-risk` (5 tools), `chowkidar-evidence` (5 tools, including Graph RAG) and `chowkidar-warehouse` (6 tools), over stdio and Streamable HTTP/SSE with a bearer token | Built and tested; called from Claude Code through `.mcp.json`; a Cloudflare tunnel was verified once ([docs](docs/MCP.md)) |
| MCP used | Official **Fetch MCP server** over stdio, called by the API (`POST /signals/{id}/enrich`); also registered in `.mcp.json` for MCP hosts | Built and integration-tested; also called from Claude Code |
| Automation | Signed outbound webhooks (`risk.created`, `approval.decided`, `pipeline.completed`); key-protected `/api/v1/internal` routes; an n8n sync-and-run workflow ([docs](docs/AUTOMATION.md)) | Executed locally with the n8n CLI; **off on the hosted pilot** |
| Guardrails | Verbatim-quote verifier, prohibited legal-advice phrases, prompt-injection markers, PII redaction before any LLM call, role-gated mutations | Built |
| Evals | 13-case golden set with 5 metric gates (13/13), paraphrase retrieval MRR, 542 API tests (3 environment-dependent skips), 41 web unit tests, Playwright e2e | Built. CI runs lint, types, pytest, Vitest and the web build; the golden set (`make evals`), `make retrieval-eval` and Playwright e2e run locally |
| Data | Postgres system of record, **DuckDB** OLAP warehouse with Parquet export and anomaly detection ([docs](docs/WAREHOUSE.md)), APScheduler ingestion | Built, deployed |

The base system was generated from a single master prompt ([`prompts/MASTER_PROMPT.md`](prompts/MASTER_PROMPT.md)). Later changes are logged in [`docs/BUILD_LOG.md`](docs/BUILD_LOG.md).

---

## Architecture

```
Federal Register · GDELT · EUR-Lex/UFLPA/Bangladesh Bank (scraper) · RSS/Atom · uploads
        │                                   ▲ Fetch MCP (enrich a signal's source page)
        ▼                                   │
Connectors + dedupe ──► Postgres (signals, obligations, risks, actions, audit)
        │                     │
        ▼                     ▼
LangGraph pipeline       Evidence chunks: structure + semantic split,
  triage → extract →     LLM context, Gemini/BGE/hash vectors + FTS
  map → score →               │
  remediate → verify ⟲        ▼
        │               Hybrid + Graph RAG search
        ▼
Risk register → draft actions → human approval → hash-chained audit → reports
        │                                   └──► signed webhooks (opt-in)
        ▼
Next.js console (SSE run progress) · REST/OpenAPI · 3 read-only MCP servers · DuckDB warehouse
```

- **Web:** Next.js 16 App Router, TypeScript, Tailwind, TanStack Query, Recharts, D3 (risk heat-map, supplier treemap), React Flow; English and Bengali UI; production CSP and security headers.
- **API:** FastAPI, SQLAlchemy 2, Alembic, Postgres + pgvector; optional Neo4j graph backend.
- **Hosting:** Render (API, Docker), Netlify (web, primary), Vercel (fallback), Supabase (Postgres and Auth).

Details: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Demo flow (5 minutes)

1. **Dashboard:** Padma Apparel has 8 risks (3 critical, 3 high, 1 medium, 1 low), and 4 approvals are waiting.
2. **Signals:** EU, Bangladesh Bank, UFLPA and GDELT signals arrive with citations. Open an off-profile Federal Register notice to see the **triage** reasons.
3. **Run pipeline:** watch the LangGraph stages light up node by node (streamed over SSE). The run summary says how many signals triage set aside.
4. **Search:** ask "ships stuck because harbour staff walked out". The port-strike notice ranks first even though the words differ, and the Graph RAG panel shows the linked suppliers.
5. **Risk detail:** score breakdown, exact quote, citation, verifier status, lineage, proposed actions.
6. **Approvals:** as the approver, record a decision with a rationale.
7. **Audit:** as the admin, verify the hash chain and find the decision event.
8. **Reports:** generate the PDF audit pack.

Before going on stage, run `make preflight ARGS="--expect-risks 8"` ([runbook](docs/RUNBOOK.md#pre-demo-checklist-t-30-minutes)).

### Accounts

| Role | Name | Local demo | Hosted pilot |
|---|---|---|---|
| Admin | Ayesha Rahman | `admin@chowkidar.demo` | `admin@chowkidar.app` |
| Analyst | Rafiq Hasan | `analyst@chowkidar.demo` | `analyst@chowkidar.app` |
| Approver | Nusrat Jahan | `approver@chowkidar.demo` | `approver@chowkidar.app` |
| Viewer | Imran Chowdhury | `viewer@chowkidar.demo` | `viewer@chowkidar.app` |

The local demo has one-click role cards. Hosted passwords are kept in the team's private access note and are never committed.

---

## Run locally

Prerequisites: Node.js 22+, pnpm, Python 3.12+, [`uv`](https://docs.astral.sh/uv/), Docker.

```bash
cp .env.example .env     # works offline as-is; add keys only for live mode
make demo                # Postgres + migrate + reseed + API + web
```

Open **http://localhost:3000** (use `localhost`, not `127.0.0.1`). API docs: **http://localhost:8000/docs**.

The default demo is deterministic and needs no keys (`LLM_MODE=mock`, `EMBEDDING_MODE=mock`). For live mode, set `LLM_MODE=hybrid`, `EMBEDDING_MODE=api`, `RAG_CONTEXTUAL_MODE=llm` and a `GEMINI_API_KEY`. To run fully local, set `OLLAMA_ENABLED=true LLM_LOCAL_ONLY=true`. See [`docs/ENVIRONMENT.md`](docs/ENVIRONMENT.md).

```bash
make check             # ruff + eslint + pyright + tsc + unit tests
make evals             # golden set (13/13)
make retrieval-eval    # paraphrase retrieval MRR@5
make e2e               # Playwright (API and web running)
make mcp-risk          # chowkidar-risk MCP server (stdio); mcp-evidence, mcp-warehouse likewise
make mcp-fetch-smoke   # real round trip through the Fetch MCP server
make test-llamacpp     # smoke-test a running llama-server
make graph-sync        # project the graph into Neo4j; graph-parity compares it with Postgres
make n8n-execute       # run the n8n sync workflow once (needs INTERNAL_API_KEY)
make refresh-evidence  # backfill LLM chunk contexts / re-embed in place
make preflight         # hosted pilot readiness check
```

---

## Honest boundaries

- **Pilot, not product.** This is a single-workspace pilot with synthetic company data. There are no customers, LOIs or revenue yet; the validation kit is in [`docs/VALIDATION.md`](docs/VALIDATION.md).
- **Feeds.** Federal Register and GDELT are live API connectors. GDELT is rate-limited and can fall back to fixtures, labelled `fixture_fallback`. EUR-Lex, UFLPA and Bangladesh Bank are read by the web scraper; when a page cannot be read it returns built-in sample bulletins, which are labelled `fixture_fallback`, never `live`. Their seeded demo signals are fixture excerpts. The RSS/Atom source was added to the hosted pilot on 2026-12-12 with `apps/api/scripts/ensure_sources.py`. As of 2026-12-20 the hosted scheduler syncs it live (85 signals); the pipeline has not been run over those signals, so the hosted register still holds the 8 seeded risks.
- **Free tiers.** Render Free sleeps when idle, which also pauses the in-process scheduler. Gemini's free tier allows 20 requests per model per day, so live runs fall back to the deterministic path or local Ollama when that runs out.
- **Graph RAG** traverses the relational graph (Postgres foreign keys, or the same graph projected into Neo4j). It is not an LLM-extracted knowledge graph, and inferred links are flagged. The hosted pilot uses Postgres; there is no hosted Neo4j.
- **Automation is local only.** Webhooks and the n8n workflow were verified on a local machine against a local receiver. On the hosted pilot `INTERNAL_API_KEY` and `WEBHOOK_URLS` are unset, so the internal routes return 404 and no webhooks are sent.
- **One API instance.** Live pipeline progress uses an in-process event bus, so it is correct only while the API runs as a single instance, as it does on Render.
- **Local models are not hosted.** Ollama and llama.cpp run on a local machine only, and llama.cpp has no recorded benchmark yet.
- **No Figma file, no fine-tuning.** The design artifact is [`docs/DESIGN.md`](docs/DESIGN.md).

Full inventory: [`docs/LIMITATIONS.md`](docs/LIMITATIONS.md).

---

## Docs

| Doc | Purpose |
|---|---|
| [`PRODUCT_SPEC.md`](PRODUCT_SPEC.md) · [`STRATEGY.md`](STRATEGY.md) | Personas, workflows, market case |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · [`docs/API.md`](docs/API.md) | System design, endpoints |
| [`docs/GRAPH_RAG.md`](docs/GRAPH_RAG.md) · [`docs/WAREHOUSE.md`](docs/WAREHOUSE.md) · [`docs/MCP.md`](docs/MCP.md) · [`docs/AUTOMATION.md`](docs/AUTOMATION.md) | Graph RAG and Neo4j, DuckDB warehouse and anomalies, MCP servers built and used, webhooks and n8n |
| [`docs/EVALS.md`](docs/EVALS.md) · [`docs/RESPONSIBLE_AI.md`](docs/RESPONSIBLE_AI.md) | Golden set and metrics; no-legal-advice, privacy, human approval |
| [`docs/ENVIRONMENT.md`](docs/ENVIRONMENT.md) · [`docs/SETUP.md`](docs/SETUP.md) · [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) | Configuration, setup, deployment |
| [`docs/PRODUCTION.md`](docs/PRODUCTION.md) · [`docs/RUNBOOK.md`](docs/RUNBOOK.md) · [`docs/CLOUD_DEPLOYMENT_STATUS.md`](docs/CLOUD_DEPLOYMENT_STATUS.md) | Pilot operations, reset, preflight, live URLs |
| [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md) | Source streams, connectors, licensing and freshness |
| [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md) · [`docs/DEMO_VIDEO.md`](docs/DEMO_VIDEO.md) · [`docs/PITCH_DECK.md`](docs/PITCH_DECK.md) · [`docs/SUBMISSION.md`](docs/SUBMISSION.md) | Demo script, recorded walkthrough, pitch, submission copy |
| [`DECISIONS.md`](DECISIONS.md) · [`BUILD_PLAN.md`](BUILD_PLAN.md) · [`docs/BUILD_LOG.md`](docs/BUILD_LOG.md) · [`docs/GAP_ANALYSIS.md`](docs/GAP_ANALYSIS.md) | Decisions, plan, build history, remediation tracker |
| [`docs/LIMITATIONS.md`](docs/LIMITATIONS.md) | What is not built or not enabled, and why |

---

## Credits

Local LLM routing, MCP Streamable HTTP/SSE transport and structure-aware chunking were adapted from [PR #1](https://github.com/A7reus/Chowkidar/pull/1) by [@shihab3point14](https://github.com/shihab3point14). The local model suite, DuckDB warehouse and Graph RAG came from PRs #2, #3 and #5 by the same contributor. The dual MCP servers came from PR #4 by [@lilyblossm3-cloud](https://github.com/lilyblossm3-cloud). Details are in [`CREDITS.md`](CREDITS.md).

**JU_StackMind** · International AI Builders Congress 2026 · <https://cloudcampbd.com/ai-builders-congress> · MIT License
