# Chowkidar — P0/P1 Gap Analysis and Remediation Tracker

**Last updated:** 2026-12-11 (P1 statuses, form-safe wording and do-not-claim list reconciled with PRs #7–#23) · **Owner:** JU_StackMind

**Purpose:** Durable record of every material shortcoming found in the 2026-10-26 evaluation, the evidence for it, and the work required to close or honestly disclose it. This file is the recovery point if the conversation context is lost.

**Authority order for current-state claims:**

1. `docs/LIMITATIONS.md` — the honest capability boundary.
2. `docs/GAP_ANALYSIS.md` — this tracker, including implementation status.
3. `docs/CLOUD_DEPLOYMENT_STATUS.md` and `docs/PRODUCTION.md` — verified hosted state.
4. `docs/SUBMISSION.md` — form-ready wording.
5. Planning documents (`STRATEGY.md`, `BUILD_PLAN.md`, `PRODUCT_SPEC.md`, `DECISIONS.md`) — historical intent, not proof of implementation.

**Rules**

- Do not mark a P0/P1 item complete unless the code, tests, and documentation agree.
- Do not check a form box for an unverified capability.
- Keep secrets out of this file and out of git.
- Update the status table and session log after every material change.
- Re-read this file, `docs/LIMITATIONS.md`, `DECISIONS.md`, and `docs/SUBMISSION.md` after any context reset.

**Status legend**

| Status | Meaning |
|---|---|
| `open` | Not started, or only documented as a gap |
| `in_progress` | Code or documentation work underway |
| `implemented` | Code exists and is covered by tests; deployment/config may still be pending |
| `verified` | Implemented, tested, and verified in the target environment |
| `blocked` | Requires user input, credentials, a third-party asset, or a decision |
| `accepted` | Deliberately not done for the preliminary; must be disclosed |

---

## 1. P0 — challenge-critical and credibility-critical

| ID | Shortcoming | Evidence (2026-10-27) | Scoring / risk impact | Required outcome | Status |
|---|---|---|---|---|---|
| **P0-1** | No autonomous live monitoring; source sync replays fixtures | Originally `DATA_MODE=fixture`; `sources.py` loaded only `data/fixtures/demo.json`; no scheduler. **Now:** live GDELT + US Federal Register connectors, `fixture\|live\|hybrid` data modes, dedupe by `(source_id, external_id)`, APScheduler job, and honest `last_sync_mode` labels | Fails the challenge's first specific ask; weakens Story, AI-Native Build, Data Lifecycle, Innovation, and Impact | Implement at least two real live connectors (GDELT + Federal Register), persist signals with dedupe, expose live/fallback mode, and schedule ingestion. Fixture mode must remain available and clearly labeled. | `verified` — hosted Federal Register `mode=live` (8 signals, second run 0), GDELT `fixture_fallback`; the first scheduled cycle fired at revision `d1f285f50e67` (GDELT `09:29:36Z`, Federal Register `09:30:00Z`, next run `10:29:36Z`). Render Free spin-down pauses the in-process scheduler; production needs an always-on instance or external scheduler |
| **P0-2** | Hosted AI is deterministic mock mode; no real model inference | Originally `/healthz` reported `llm_mode=mock`; no hosted Gemini/Groq call. **Now:** `LLM_MODE=mock\|live\|hybrid`, LiteLLM calls with deterministic fallback, provider cooldown, sanitized errors, and `llm_live_ready` in health/meta. On 2026-10-27 Render reported `llm_live_ready=true`, and a hosted `mode=live` pipeline run over a temporary Federal Register signal produced a model-generated rationale (confidence `0.96`), 0 errors, and 1 verified risk; the temporary records were removed after verification | Judges may see a rules engine, not AI; weakens AI-Native and agent scores | Add a truthful `hybrid` LLM mode: try Gemini/Groq through LiteLLM, fall back to deterministic mock, and expose `llm_live_ready` in health/meta. Enable on the hosted service only when keys are present. | `verified` — hosted live inference confirmed on 2026-10-27 at revision `698773f1800d`; fallback remains available when providers fail |
| **P0-3** | "Agentic" is a fixed linear DAG | Originally `_build_graph()` had fixed edges only. **Now:** conditional `verify → repair\|persist`, one bounded repair cycle, verbatim-quote re-retrieval, routing metadata, and `repair_attempts` persisted on the run and risk | Undercuts the central agentic claim and the agent/orchestration form field | Add conditional routing and a bounded repair loop: verifier failure triggers evidence re-retrieval and one re-verification; unresolved risks are marked `needs_review`. Persist routing/attempt metadata. | `implemented` — local repair smoke + tests; hosted pipeline run completed (8 verified risks, no repair triggered) |
| **P0-4** | No commercial validation | `STRATEGY.md` validation plan was future tense; no interviews, LOIs, design partners, revenue, or pricing tests in the repo | Business Value 20%; Story/Proof credibility | Create a validation kit and evidence log. Execute interviews/LOIs only if real evidence can be collected; never invent traction. If not executed, disclose `0 interviews` in the form. | `implemented` — kit created; evidence log is honestly `0 interviews` |
| **P0-5** | Submission data gaps | No Figma/design link; team size, NRB status, and female-member status unknown; video not produced originally | Up to 19 form points at risk; presentation criterion | Create a public design artifact (architecture + wireframes) usable as the design link; add a team-data checklist with blanks; assign video owner. Do not invent team data. | `implemented` — `docs/DESIGN.md` public link verified `200`; team fields intentionally blank; a 2:45 captioned local walkthrough exists (`docs/assets/demo-walkthrough.mp4`), with YouTube upload pending; form packet prepared |

### P0 acceptance criteria

- **P0-1:** `POST /api/v1/sources/{id}/sync` for `gdelt` and `us_federal_register` makes a real HTTP request, inserts new signals with citations, deduplicates by `(source_id, external_id)`, records `last_sync_mode=live`, and returns `mode=live`. A failure sets `status=error` (or `degraded` in hybrid fallback) and never reports a fake healthy live sync. A scheduler can run the same path without an HTTP request.
- **P0-2:** `LLM_MODE=hybrid` attempts a real LiteLLM call when keys are present; on failure it records the fallback and continues deterministically. `/healthz` exposes `llm_mode` and `llm_live_ready`. No secret is logged.
- **P0-3:** The graph contains at least one conditional edge and one bounded repair cycle. A failed verification can be repaired once from retrieved evidence, then either verifies or is persisted as `needs_review`. Tests cover the route decision and attempt cap.
- **P0-4:** `docs/VALIDATION.md` contains the interview guide, LOI template, pricing hypotheses, and an evidence log that states exactly what has and has not been done.
- **P0-5:** `docs/DESIGN.md` and a public design artifact exist; `docs/SUBMISSION.md` has a team-data checklist with unknown values clearly marked, not guessed.

### Implementation evidence (2026-10-26)

- **P0-1 — live connectors and scheduler**
  - `apps/api/app/connectors/` contains `gdelt.py`, `federal_register.py`, `base.py`, and a registry. Both connectors are key-free and normalize into the shared `ConnectorSignal` contract.
  - `apps/api/app/services/sources.py` supports `fixture`, `live`, and `hybrid`; it dedupes on `(source_id, external_id)`, stores evidence chunks, matches suppliers only on exact name mentions, and writes `last_sync_mode`, `last_signal_count`, and `last_error`.
  - `apps/api/app/services/scheduler.py` runs the same service path through APScheduler when `ENABLE_SCHEDULER=true`; `main.py` starts and stops it in the lifespan.
  - `POST /api/v1/sources/{id}/sync` persists failed-run state and audit evidence before returning `502` for a hard live failure.
  - Migration `9c1e4f2a7b10_live_connectors.py` applied; `make migrate` and `make seed` passed with 5 sources, 13 signals, 11 obligations, 8 risks, 21 actions, 5 approvals, 12 audit events, and 14 evidence chunks after structure-aware chunking.
  - **Federal Register live evidence:** `mode=live`, 8 signals created, source `healthy`; a second run returned `mode=live` and `0` new signals because of dedupe.
  - **GDELT fallback evidence:** the public API returned `429` and rate-limit HTML despite the connector's five-second retry. Hybrid sync returned `mode=fixture_fallback`, source `degraded`, `0` new signals, and a sanitized `last_error`. It never reported a fake healthy live sync.
  - **Hosted status (verified):** Render reports `data_mode=hybrid`, `live_connectors_enabled=true`, `scheduler_enabled=true`, and `scheduler_running=true`. The live connector evidence was captured at revision `8caca3eef555`. The scheduler arming fix was first verified at revision `94c2a19f91c4`; the first scheduled cycle then fired at revision `d1f285f50e67`. In that cycle GDELT recorded `last_synced_at=2026-10-26T09:29:36.732196Z` with `mode=fixture_fallback` and 0 new signals, and Federal Register recorded `last_synced_at=2026-10-26T09:30:00.053271Z` with `mode=live` and 0 new signals because of dedupe. `scheduler_next_run_at` advanced from `2026-10-26T09:29:36.398084Z` to `2026-10-26T10:29:36.398084Z`, proving the interval job fires rather than merely being armed. A hosted Federal Register manual sync had returned `mode=live` with 8 signals and source `healthy`; a second manual sync returned `mode=live` with 0 signals because of dedupe. A hosted GDELT manual sync returned `mode=fixture_fallback`, source `degraded`, and the sanitized rate-limit error. The scheduler initially reported `scheduler_running=true`, but inspection showed no source had synced since the manual run. Root cause: `next_run_time=None` was passed explicitly when `SCHEDULER_RUN_ON_START=false`, which left the APScheduler job paused. The code now omits that option so the interval trigger arms normally; `scheduler_next_run_at` is exposed in `/healthz` and `/api/v1/meta`; `apps/api/tests/test_scheduler.py` covers both `run_on_start` branches. The fix is deployed, and the observed cycle confirms scheduled ingestion works at the current revision.

- **P0-2 — hybrid LLM path**
  - `apps/api/app/agents/llm.py` accepts `mock|live|hybrid`, routes by model prefix, adds a 90-second per-provider cooldown after failures, and stores only sanitized provider error types.
  - Default model slots now use `gemini/gemini-3.5-flash`; `gemini-3.8-flash` timed out locally and `gemini-pro-latest` had zero free-tier quota. Groq `openai/gpt-oss-120b` remains the fallback.
  - `/healthz` exposes `llm_live_ready`; `/api/v1/meta` lists five streams with connector/mode and exposes live-connector and scheduler readiness.
  - **Local hybrid evidence:** a live pipeline run completed in 18.4 seconds with 2 signals, 2 obligations, 2 risks, 4 actions, and no errors. Gemini/Groq calls succeeded; one risk verified and one persisted as `needs_review`.
  - **Hosted live evidence (2026-10-27):** Render reported revision `698773f1800d`, `llm_mode=hybrid`, and `llm_live_ready=true`. A single `mode=live` pipeline run over a temporary duplicate Federal Register signal completed with 1 obligation, 1 risk, 2 actions, 0 errors, and 1 verified risk. The risk rationale was model-generated, cited the source text, and carried confidence `0.96`; `repair_attempts=0`. The temporary signal, risk, obligation, actions, evidence chunks, and agent run were deleted afterward, restoring the pilot counts to 20 signals, 21 obligations, and 18 risks. Audit events were retained.

- **P0-3 — bounded repair loop**
  - `route_after_verify()` sends unresolved risks to one repair cycle, then persists; `pipeline_max_repair_attempts` bounds the cycle.
  - `repair_evidence()` re-retrieves a verbatim quote from the signal/chunks, restores a valid citation URL, and never changes severity or invents facts. Unresolved evidence remains `needs_review`.
  - Routing and `repair_attempts` are persisted in `AgentRun.output` and risk `extra`.
  - **Smoke evidence:** routing showed `verify attempt 0` → `repair attempt 1` (`chunks_retrieved=1`, replaced a non-verbatim quote) → `verify attempt 1`; one risk still remained `needs_review` because the repaired quote did not satisfy the verifier.
  - **Hosted evidence:** a hosted pipeline run over 8 Federal Register signals created 8 obligations, 8 risks, and 16 actions with 0 errors; all 8 risks verified on `verify attempt 0`, and `repair_attempts=0`. A second hosted `mode=live` run on 2026-10-27 created 1 obligation, 1 risk, and 2 actions with 0 errors; the risk verified on `verify attempt 0` with `repair_attempts=0`. The deployed conditional route exists and is exercised by tests and the local smoke, but neither hosted run needed a repair.
  - **Tests:** `apps/api/tests/test_connectors.py` and `apps/api/tests/test_pipeline_routing.py` cover connector normalization/dedupe/failure wrapping and the repair route/attempt cap/verbatim repair.

- **P0-4 — validation kit**
  - `docs/VALIDATION.md` contains the interview guide, LOI template, pricing hypotheses, and an evidence log.
  - **Honest status:** `0` interviews, `0` LOIs, `0` design partners, `0` revenue. No traction may be claimed.

- **P0-5 — design artifact**
  - `docs/DESIGN.md` contains the design principles, information architecture, user flows, screen wireframes, design tokens, component inventory, accessibility notes, and the evidence/approval interaction model.
  - The public link is the GitHub-rendered file: `https://github.com/A7reus/Chowkidar/blob/main/docs/DESIGN.md` (verified `200` on 2026-10-26). No Figma account was created; this document is the design artifact substitute.
  - Team size, member names, team lead, NRB status, and female-member status are intentionally left blank by the user's 2026-10-26 decision; no diversity bonus is claimed. A 2:41 captioned local walkthrough exists at `docs/assets/demo-walkthrough.mp4`; the YouTube upload is pending and the form still uses a placeholder.

---

## 2. P1 — high-impact capability and documentation gaps

| ID | Gap | Evidence (2026-10-27) | Impact | Required outcome | Status |
|---|---|---|---|---|---|
| **P1-1** | RAG depth is overstated | **Now:** `apps/api/app/rag/chunking.py` splits at recognized legal headings and, inside long sections, by sentence-embedding similarity (`semantic_split`, PR #9). `apps/api/app/rag/contextual.py` adds an LLM-written context per chunk (PR #9). `apps/api/app/rag/graph_rag.py` fuses hybrid retrieval with a 1–3 hop entity walk (PR #5). An optional Neo4j backend runs the same walk in Cypher over a projection, with Postgres fallback (PR #19). Hosted embeddings use `gemini-embedding-001`. No late interaction; BGE-M3 and a cross-encoder reranker are optional and not benchmarked | RAG rows/bonus; technical credibility | Claim only what is built and tested: structure-aware + semantic chunking, contextual retrieval, pgvector/FTS hybrid with RRF and lexical reranking, relational Graph RAG, optional Neo4j. | `implemented` — all of the above are tested; paraphrase MRR@5 0.667 → 1.000 on 5 queries over 14 chunks; Neo4j 24/24 parity locally only, hosted on Postgres. No late interaction, no LLM-extracted knowledge graph |
| **P1-2** | MCP is built but not used in the product path | **Now:** three read-only servers built (`chowkidar-risk`, `chowkidar-evidence`, `chowkidar-warehouse`; 16 tools, 3 prompts, 3 resources) over stdio or fail-closed Streamable HTTP/SSE. The API consumes the official Fetch MCP server over stdio for `POST /signals/{id}/enrich` (PR #8; opt-in, SSRF-guarded, audited). The project `.mcp.json` (PR #14) registers all three servers and Fetch; on 2026-12-11 Claude Code called `dashboard_summary`, `search_evidence_with_graph` (14 nodes, 21 edges for "SinoFab UFLPA ownership"), `warehouse_status` and Fetch through it | MCP category 20+ | Integrate one external MCP server into a product step, or disclose only "built" and "not in the product path." | `implemented` — Fetch MCP is in the product path (opt-in, `MCP_FETCH_ENABLED=false` by default, not enabled on the hosted pilot); Claude Code used as an MCP host locally. No hosted MCP endpoint; the pipeline itself does not call MCP; Claude Desktop and Cursor not tried |
| **P1-3** | n8n workflow is inactive and inconsistent | Originally `infra/n8n/workflows/stream-sync.json` was `active: false`, called a UUID route by slug, and sent `X-Internal-Key` to a JWT route. **Now (PR #17):** key-protected `/api/v1/internal` routes address sources by slug; the replaced workflow lists sources, syncs each, runs the pipeline once and can notify; signed outbound webhooks (`risk.created`, `approval.decided`, `pipeline.completed`, `webhook.test`) | Automation bonus; Data Lifecycle | Fix route/auth or replace with the in-process scheduler; activate and run once, or remove active claims. | `implemented` (locally verified) — imported and executed with the n8n CLI against a local API; webhooks reached a local signature-checking receiver. Not on the hosted pilot: `INTERNAL_API_KEY` and `WEBHOOK_URLS` are unset, so internal routes 404 and webhooks are off. The APScheduler remains the hosted ingestion path |
| **P1-4** | Ollama/local models were not previously run | **Now:** `OLLAMA_ENABLED`, `LLM_PREFER_LOCAL`, and `LLM_LOCAL_ONLY` are implemented. A 4-model Ollama suite (`qwen2.5:3b`, `llama3.2:3b`, `deepseek-r1:1.5b`, `gemma2:2b`) with role routing passed 4/4 (`docs/benchmarks/local_models_20261120_0751.md`). PR #13 adds llama.cpp `llama-server` (`LLAMACPP_ENABLED`, `make test-llamacpp`) as a second runtime. The default `qwen2.5:7b` was not pulled, and no local model is deployed on Render | Up to 13 checklist points | Run a small model locally, execute one extraction, capture logs; or leave as honest zero. | `implemented` — Ollama suite benchmarked locally; llama.cpp routing unit-tested only, **no llama.cpp benchmark recorded yet**; no local model on Render and no default-7B, hosted, quality, or latency claim |
| **P1-5** | Evals are weak and internally inconsistent | 7 synthetic cases, all metrics `1.0`, same deterministic path; no adversarial/held-out set; `docs/EVALS.md` and `docs/ARCHITECTURE.md` list different five-gate sets; duplicate remediation call in `services/evals.py` | Evals field; technical trust | Add 10–20 edge/adversarial cases, report failures, remove duplicate call, reconcile gate names to code. | `implemented` — `golden-set-v2` covers all 13 seeded signals (13/13, metrics `1.0`); 5 adversarial verifier tests and a coverage-regression test added; gate names reconciled. Still synthetic and deterministic-only; not a broad 10–20-case adversarial corpus or live-model benchmark |
| **P1-6** | No real observability or lineage | `agent_runs.trace_id`, audit log, `last_synced_at` only; no OpenLineage/Phoenix/Sentry/PostHog; no cost/latency dashboard; no end-to-end lineage view | Lineage field; Data Lifecycle | Add a lineage view/table (source → signal → obligation → risk → action → report) and structured logs with trace IDs. | `implemented` — `GET /risks/{id}/lineage` and a risk-detail panel show source → signal → obligation → risk → evidence/actions/approvals → reports/audit; `trace_id` persisted in `Risk.extra` by pipeline and seed. No OpenTelemetry/OpenLineage export, distributed tracing, or cost/latency dashboard |
| **P1-7** | PII/responsible-AI doc/code mismatch | `core/security.py` redacts email, phone, NID, passport; docs claimed IBAN; no Presidio/Llama Guard; browser tokens in local storage; no MFA/RLS/DPA/retention policy. **Now:** IBAN claim removed; docs state the boundary | Privacy/guardrails; Responsible AI 20% | Add IBAN pattern or remove claim; add retention/data-flow/DPA notes; document local-storage risk; do not claim Presidio/Llama Guard. | `implemented` — claim removed; broader privacy gaps disclosed |
| **P1-8** | Admin and multi-tenancy gaps | Script-based provisioning; no invite/role-change UI; single workspace; no billing | Business/scalability; product completeness | Disclose as single-workspace pilot; add admin UI only if time; never claim SaaS readiness. | `accepted` for preliminary |
| **P1-9** | Data quality and licensing | Fixture data for three streams; dedupe by `external_id` now implemented; no freshness SLO or source license/ToS review. **Now:** source licensing disclosure and freshness expectations added to `docs/DATA_SOURCES.md`; the three former fixture streams are read by the web scraper, whose sample-bulletin fallback is labelled `fixture_fallback`, never `live` (PR #22) | Data Lifecycle 25 | Add validation/dedupe/freshness metrics and a source license table; document fixture provenance. | `implemented` — dedupe, license disclosure, and freshness expectations documented; no enforced SLO or formal terms review |
| **P1-10** | Checklist gaps | **Now:** `make mcp-http` and `make mcp-tunnel` (Cloudflare quick tunnel) exist for the read-only MCP endpoint. A quick tunnel was executed and verified on 2026-10-31: `401` without a bearer token, `200` with it, and `tools/list` returned six tools over the public HTTPS URL. The quick-tunnel URL was ephemeral and was shut down; no persistent public MCP endpoint exists. No listed frontend AI tool, no AI-DLC framework, and no fine-tuning | AI stack points | Honest zeros. Optional truthful quick wins: Cloudflare Tunnel for the local MCP demo, OpenCode in an "other" field if available. Do not check unimplemented boxes. | `implemented` — Cloudflare quick tunnel verified once; ephemeral only, not a hosted demo URL; no frontend AI tool, AI-DLC framework, or fine-tuning claim |

---

## 2a. PR #1 intake and adaptation (2026-10-27)

PR [#1](https://github.com/A7reus/Chowkidar/pull/1) (`review/hackathon-readiness`, author `shihab3point14`) was reviewed read-only and was **not merged**: the branch is `CONFLICTING`/`DIRTY`, and only selected changes were adapted onto current `main`. Attribution for the adapted work is recorded in [`CREDITS.md`](../CREDITS.md).

| PR item | Decision | Adaptation and boundary |
|---|---|---|
| LLM routing + local Ollama | **Adapted** | Added `OLLAMA_ENABLED`, `LLM_PREFER_LOCAL`, and the new `LLM_LOCAL_ONLY` flag, plus configured-provider filtering and Ollama-first routing. `LLM_PREFER_LOCAL` can still fall back to configured cloud providers; `LLM_LOCAL_ONLY=true` excludes them and requires `OLLAMA_ENABLED=true`. Local smoke used cached `qwen2.5:3b`, not the default `qwen2.5:7b`; no hosted local model or quality claim. |
| MCP Streamable HTTP | **Adapted with hardening** | stdio remains the default; `--transport http` or `sse` and host/port options were added. HTTP/SSE now **fail closed**: `CHOWKIDAR_MCP_HTTP_TOKEN` is required, and `--allow-unauthenticated` is rejected for non-loopback hosts or when a token is set. `make mcp-http` refuses to start without a token. |
| Structure-aware chunking | **Adapted** | New chunks start at recognized legal headings (`Article`, `Section`, `Chapter`, `Part`, `Annex`, `Schedule`, `Rule`, `Title`, `§`), store a per-section path, and mark metadata `chunking=structure-aware`. Wording is “splits at recognized legal headings,” not “never straddles two articles”; long sections still sentence-split. Seed evidence chunks: 13 → 14. |
| Keep-warm GitHub Action | **Rejected** | The PR's schedule would keep Render Free awake for roughly 744 of 750 monthly hours, changes scheduler behavior, and depends on GitHub cron/timeout behavior. Not added. Render Free spin-down remains disclosed. |
| README hunk | **Not taken** | The PR's `README.md` change conflicts with current `main`; capability rows were reconciled manually instead. |
| Tests and docs | **Adapted** | Routing, config, chunking, and MCP CLI tests added; docs updated to the implemented boundaries. |

**Verification:** targeted API tests pass; `make check` passes **97 API tests + 8 web tests**; `make evals` remains **7/7**; local Ollama `qwen2.5:3b` pipeline smoke completed with 0 errors, `repair_attempts=1`, verification `needs_review`; MCP HTTP rejects requests without a bearer token and accepts the configured token. Committed and pushed as `322bc24`; Render auto-deployed `322bc2456868`; hosted `/healthz` returned `status=ok` and `/api/v1/meta` exposed the local-LLM flags. CI run `40511498824` passed. Existing hosted evidence was not reseeded. The PR was closed unmerged on 2026-10-27 after the public credit comment; attribution for the adapted work is recorded in `CREDITS.md`.

---

## 3. Documentation and claim reconciliation

| File / claim | Problem | Required action | Status |
|---|---|---|---|
| `STRATEGY.md` | "Status: Decision draft — no product code yet"; aspirational graph RAG, n8n, Ollama, 3 MCP servers, Cloudflare Tunnel, RAGAS/DeepEval/Presidio/Llama Guard | Add "historical strategy, superseded by LIMITATIONS" banner; mark unbuilt items as future | `resolved` — banner added; unbuilt items named |
| `BUILD_PLAN.md` | Draft plan with unbuilt admin invite, local Ollama path, graph RAG, MCP clients | Add status banner and link to `LIMITATIONS.md` | `resolved` — banner added |
| `PRODUCT_SPEC.md` | F12 admin invite/role change, F16 local model path, graph RAG described as current | Mark as planned/not implemented | `resolved` — banner added; unimplemented features named |
| `DECISIONS.md` | Status said cutover blocked on Supabase Auth keys; stack table implied Neo4j/n8n/Ollama active | Update to production-pilot status; mark optional components not wired | `resolved` — status, stack table, and session log updated |
| `docs/API.md` | Called hosted service a "demo"; source sync described as fixture-only | Rename to production pilot (single workspace) and note data/LLM modes | `resolved` — base URL, health/meta/sync notes, and `502` behavior updated |
| `README.md` | "monitors" without fixture qualifier; Compose line implied Neo4j/Ollama/n8n active | Qualify live vs fixture; clarify optional services | `resolved` — implemented table and limitations updated |
| `docs/RESPONSIBLE_AI.md`, `docs/ARCHITECTURE.md` | Claimed IBAN redaction not present in code | Add IBAN pattern or remove claim | `resolved` — claim removed; code boundary stated |
| `docs/EVALS.md` vs `docs/ARCHITECTURE.md` | Different five-gate names | Reconcile to the code and one list | `resolved` — both now use extraction accuracy, citation coverage, verifier pass rate, no-legal-advice rate, priority agreement |
| `docs/SUBMISSION.md` | One-liner said "monitors" while limitations say fixture | Qualify the one-liner immediately | `resolved` — current data reality added immediately below the one-liner |
| `README.md`, `docs/{LIMITATIONS,SUBMISSION,COMPETITION_CONTEXT,MCP,ARCHITECTURE}.md` | After PRs #13–#23 the docs still said "2 MCP servers", "no n8n", "no webhooks", "Neo4j not wired", "EUR-Lex/UFLPA fixture-backed" and old test counts | Reconcile with the merged code; keep hosted-vs-local boundaries | `resolved` — 2026-12-11 |

### Form-safe wording

Use these until the corresponding capability is verified:

- **Monitoring:** "GDELT and the US Federal Register have live API connectors; Bangladesh Bank, EUR-Lex and UFLPA pages are read by a DOM/Playwright web scraper; seven government RSS/Atom feeds are read by an RSS connector (on the hosted pilot since 2026-12-12). All use dedupe and an in-process scheduler. When a source cannot be read, hybrid mode falls back to fixtures or sample bulletins and labels the run `fixture_fallback`; a failed live run is never reported as healthy. Seeded demo signals are fixture excerpts."
- **Agentic:** "LangGraph-orchestrated risk pipeline (ingest → triage → extract → map → score → remediate → verify → conditional repair → persist) with human-in-the-loop approval and deterministic fallback."
- **RAG:** "Structure-aware chunking at recognized legal headings with semantic splitting inside long sections, LLM-written chunk context (contextual retrieval), pgvector/Postgres FTS hybrid retrieval with reciprocal rank fusion and lexical reranking, and relational Graph RAG (1–3 hops) with an optional Neo4j backend. Not late interaction or an LLM-extracted knowledge graph."
- **MCP:** "Built three read-only FastMCP servers (16 tools) over stdio or Streamable HTTP/SSE; HTTP requires a bearer token by default and `--allow-unauthenticated` is loopback-only. The API consumes the official Fetch MCP server (opt-in) to enrich a signal's source page. Claude Code was used as an MCP host for all four servers via the project `.mcp.json`. No hosted MCP endpoint."
- **Local models:** "A 4-model Ollama suite with role routing passed a local benchmark (4/4); llama.cpp `llama-server` is routed as a second runtime and unit-tested, with no benchmark recorded yet. No local model runs on the hosted pilot. `LLM_LOCAL_ONLY=true` is the hard no-cloud path."
- **Automation:** "Signed outbound webhooks and an n8n sync-and-run workflow, executed locally with the n8n CLI against a local API. Not enabled on the hosted pilot."
- **Deployment:** "Single-workspace production pilot with Supabase auth, RBAC, audit trail, and durable reports; not multi-tenant SaaS. Live ingestion, hybrid modes, and scheduled ingestion are deployed; Federal Register live sync is hosted-verified. Hosted LLM inference is enabled and verified (`llm_live_ready=true`), with deterministic fallback when a provider fails. A public `/docs` page shows live aggregate status."
- **Evals:** "Thirteen synthetic golden cases, all five gates pass; demo-scale, not a legal benchmark."

---

## 4. Do-not-claim list

Do not claim any of the following unless the status changes to `verified` with evidence:

- Autonomous monitoring of live streams beyond the connectors actually enabled.
- Real LLM inference on the hosted service unless `/healthz` reports `llm_live_ready=true`; that condition is now verified, but fallback may still occur when providers fail.
- Multi-agent autonomy, planning, memory, or agent-to-agent delegation.
- Late interaction, or an LLM-extracted knowledge graph. (Semantic chunking, contextual retrieval and relational Graph RAG are now implemented and tested.)
- Neo4j or Aura on the hosted pilot. Neo4j is an optional backend verified locally only.
- MCP use from Claude Desktop, Cursor, or any host other than Claude Code; Fetch MCP enrichment enabled on the hosted pilot.
- A persistent publicly exposed MCP HTTP endpoint. A Cloudflare quick tunnel was verified once on 2026-10-31, but the URL was ephemeral and is closed; the servers remain local/opt-in and no hosted MCP endpoint exists.
- n8n automation or webhooks running on the hosted pilot, a watched n8n schedule firing, or delivery to a real Slack/Teams workspace.
- Hosted local-model inference, default `qwen2.5:7b` results, llama.cpp benchmark results, or local-model quality/latency claims beyond the committed Ollama benchmark log.
- Multi-instance live pipeline progress (the SSE bus is in-process).
- Fine-tuning, LoRA, or a training-data pipeline.
- Customer discovery, LOIs, pilots, revenue, or pricing validation.
- Multi-tenancy, SSO, billing, SOC 2, MFA, RLS, DPA, or retention policy.
- Legal advice or legal compliance determinations.

---

## 5. Remediation sequence

| Order | Work | Why | Status |
|---:|---|---|---|
| 1 | Record this gap analysis and update `DECISIONS.md` | Prevent context loss and claim drift | `implemented` |
| 2 | Implement GDELT + Federal Register connectors, source mode fields, scheduler, and tests | Closes P0-1; directly addresses challenge fit | `implemented` |
| 3 | Add `hybrid` LLM mode and live-readiness reporting | Closes P0-2 without making the demo fragile | `implemented` |
| 4 | Add conditional routing + bounded repair loop to the LangGraph pipeline | Closes P0-3 | `implemented` |
| 5 | Add `docs/VALIDATION.md` and `docs/DESIGN.md` + design artifact | Closes P0-4/P0-5 documentation portions | `implemented` |
| 6 | Reconcile current-state docs and update `LIMITATIONS.md` | Prevents judge-visible contradictions | `implemented` |
| 7 | Run tests, local live-connector smoke, and hosted QA | Verify before form | `completed` — local checks pass; hosted hybrid env, Federal Register live sync, GDELT fallback, pipeline runs, scheduler arming, the first scheduled cycle, and hosted live LLM inference are verified |
| 8 | Fill the official form with placeholders and stop before submission | User approved filling with placeholders on 2026-10-26; submission still needs separate explicit approval | `in_progress` — form packet prepared in `docs/SUBMISSION.md` section 10; portal session unavailable |
| 9 | Adapt selected PR #1 improvements (local Ollama routing, MCP HTTP/SSE, structure-aware chunking) without merging the PR | Close P1-1/P1-4 portions and improve MCP deployability while preserving fail-closed auth | `implemented` — at the time: `make check` 97 API + 8 web and `make evals` 7/7; keep-warm workflow rejected; deployed in `322bc2456868` with hosted health `ok`. Later P1-5/P1-6 raised the checks to 106 API tests and 13/13 evals; on 2026-12-11 `main` has 469 API tests (2 skipped) and 32 web tests |
| 10 | Implement P1-5 (`golden-set-v2`) and P1-6 (risk lineage) | Close the two remaining high-impact capability gaps without overclaiming live-model or observability depth | `implemented` — 13/13 golden cases with adversarial tests; lineage endpoint and panel with trace IDs; committed as `2e95cd2`; CI green; Render revision `2e95cd283d46` |
| 11 | Record a real demo video and prepare the YouTube upload package | Replace the video placeholder with an actual artifact without inventing a YouTube URL | `implemented` — 2:45 captioned local walkthrough committed as `f7f9dde`; upload metadata in `docs/DEMO_VIDEO.md`; YouTube upload remains pending |
| 12 | Execute and verify the optional Cloudflare quick tunnel for the local MCP endpoint | Close P1-10 truthfully without leaving a public endpoint exposed | `implemented` — public HTTPS verification returned `401`/`200` and six tools; quick tunnel shut down; no persistent endpoint |

---

## 6. Verification checklist

Run from the repository root:

```bash
make check                 # ruff, pyright, API tests, web tests
make migrate               # after adding the source columns
make seed                  # local fixture demo
make api                   # local API
make web                   # local web
```

Optional local-model and MCP transport smoke:

```bash
# Local Ollama (no cloud keys required for LLM_LOCAL_ONLY)
make ollama-pull OLLAMA_PULL_MODEL=qwen2.5:3b
# Start the API with OLLAMA_ENABLED=true LLM_LOCAL_ONLY=true LLM_MODE=hybrid,
# then run one pipeline/extraction and confirm the run used ollama/...

# MCP over HTTP: fail closed without a token
make mcp-http                          # exits unless CHOWKIDAR_MCP_HTTP_TOKEN is set
CHOWKIDAR_MCP_HTTP_TOKEN=test-token make mcp-http
curl -i http://127.0.0.1:8765/mcp      # 401 without Authorization
```

Live connector smoke (local, with Postgres running):

```bash
# Start Postgres only
docker compose -f infra/docker-compose.yml up -d postgres

# Apply the new migration and reseed
make migrate
make seed

# Start the API with live-capable modes for the smoke test
cd apps/api
DATA_MODE=hybrid LLM_MODE=hybrid ENABLE_SCHEDULER=false \
  uv run uvicorn app.main:app --host 127.0.0.1 --port 8000

# In another shell, obtain a demo analyst token and sync the live sources.
# Do not paste real credentials into logs.
```

Expected source response after a Federal Register live sync:

```json
{
  "signals_created": 8,
  "message": "Synced US Federal Register — Trade & supply-chain rules: 8 new live signal(s).",
  "mode": "live",
  "connector": "federal_register"
}
```

A second run should return `signals_created: 0` with `mode: "live"` because of dedupe. A GDELT rate-limit failure in hybrid mode should return `mode: "fixture_fallback"`, `source.status: "degraded"`, and a sanitized `last_error` — never `mode: "live"` with a healthy status.

Expected health after enabling hybrid mode with keys:

```json
{
  "status": "ok",
  "llm_mode": "hybrid",
  "llm_live_ready": true,
  "data_mode": "hybrid",
  "scheduler_enabled": true,
  "scheduler_running": true,
  "scheduler_next_run_at": "2026-10-26T09:10:00+00:00"
}
```

Current hosted state (2026-10-27): `llm_mode=hybrid`, `llm_live_ready=true`, `data_mode=hybrid`, `scheduler_enabled=true`, `scheduler_running=true`, and `scheduler_next_run_at` is non-null. Health at the PR #1 feature deploy `322bc2456868` reported `status=ok`, `database=ok`, `auth_mode=supabase`, `demo_mode=false`, `live_connectors=["federal_register","gdelt"]`, and next run `2026-10-27T14:24:07Z`; later docs-only pushes may advance the reported revision without runtime change. `/api/v1/meta` reports `llm_local_enabled=false`, `llm_prefer_local=false`, and `llm_local_only=false`. The PR #1 adaptation is deployed in this revision; existing hosted evidence was not reseeded, and no local model or MCP HTTP endpoint is hosted. A hosted `mode=live` pipeline run on the same date produced a model-generated rationale (confidence `0.96`), 0 errors, and 1 verified risk; the temporary verification records were removed afterward. Fallback remains available when providers fail. The first scheduled cycle was captured at revision `d1f285f50e67`: GDELT `09:29:36Z` (`fixture_fallback`, 0 new), Federal Register `09:30:00Z` (`live`, 0 new due to dedupe), next run advanced to `10:29:36Z`. Every Render deploy resets the interval, so treat the revision and next-run as a snapshot.

---

## 7. Open blockers and user decisions

| Blocker | Why it matters | Owner | Status |
|---|---|---|---|
| Team size, member names, team lead, NRB status, female-member status | Up to 7 Team points; cannot be invented | User | `accepted` — intentionally blank per user decision; no bonus claimed |
| Public design link | `docs/DESIGN.md` is public at the GitHub URL (verified 2026-10-26). A Figma file would need a user account. | User/operator | `resolved` — substitute live |
| Gemini/Groq keys available on Render | Real LLM inference on hosted service; `llm_live_ready=true` and a hosted `mode=live` pipeline run with a model-generated rationale were verified on 2026-10-27. | User/operator | `resolved` — keys set on Render and verified; fallback remains available |
| Observe one scheduled ingestion cycle | Confirms the APScheduler path fires on Render, not just that it is running | Operator | `resolved` — first cycle observed on 2026-10-26 at revision `d1f285f50e67`: GDELT `09:29:36Z` (`fixture_fallback`, 0 new), Federal Register `09:30:00Z` (`live`, 0 new due to dedupe), next run `10:29:36Z`. Render Free spin-down still pauses the scheduler; production needs an always-on instance or external scheduler |
| Video owner and recording | Official form requires a YouTube URL | User | `in_progress` — 2:41 captioned local recording ready; YouTube upload and URL still pending; form placeholder retained |
| Supabase database password rotation | Security hygiene; requires updating Render `DATABASE_URL` | User/operator | `accepted` — zero-real-user pilot; rotate before real users; not a submission blocker |
| PR #1 closed unmerged | The selected parts were adapted manually; the branch was `CONFLICTING`/`DIRTY` and was closed on 2026-10-27 after the credit comment; attribution is recorded in `CREDITS.md` | User/maintainer | `resolved` — credited and closed; do not claim the PR was merged |
| Local model/tunnel verification | Default `qwen2.5:7b` was not pulled; the Cloudflare quick tunnel was verified once on 2026-10-31 but is ephemeral and closed | Operator | `accepted` — do not claim 7B quality or a persistent public MCP endpoint; tunneling may be described as a one-time local verification |

---

## 8. Session log

| Date | Change | Files | Verification |
|---|---|---|---|
| 2026-10-26 | Recorded the full P0/P1 evaluation, evidence, acceptance criteria, form-safe wording, and blockers | `docs/GAP_ANALYSIS.md` | Documentation review |
| 2026-10-26 | Implemented live connectors, hybrid modes, scheduler, and bounded repair loop; added validation/design artifacts | API, web, fixtures, migration, tests, docs | Local live connector smoke, hybrid pipeline smoke, API 75 tests |
| 2026-10-26 | Reconciled current-state docs and added historical banners to planning documents | `README.md`, `DECISIONS.md`, `STRATEGY.md`, `BUILD_PLAN.md`, `PRODUCT_SPEC.md`, `docs/*` | `make check` clean; fresh-database migration test; `make seed` baseline 5/13/11/8/21/5/12/13 |
| 2026-10-26 | Committed and pushed the P0 implementation and documentation reconciliation; verified the public design link | `main` at `5f224ca` | Design URL `200`; hosted health still on `2bfaed71372c` (`mock`/`fixture`) pending Render deploy |
| 2026-10-26 | Render deployed the new code; verified hosted five-stream UI and new health fields; corrected docs to distinguish deployed code from pending env cutover | `main` at `8caca3e` | Hosted health `revision=5f224ca4e060`, `llm_mode=mock`, `data_mode=fixture`; Netlify pilot login + `/sources` five-stream check passed |
| 2026-10-26 | Render applied the hybrid/scheduler environment; verified hosted Federal Register live sync, dedupe, GDELT fallback, and a full pipeline run; added `scheduler_running` to meta | `main` after `ef6de4a`; `meta.py`, `test_api_contract.py`, docs | Hosted health at `8caca3eef555`: `data_mode=hybrid`, `scheduler_running=true`, `llm_live_ready=false`; FedReg `mode=live` 8→0; GDELT `fixture_fallback`; pipeline 8 signals → 8 risks → 16 actions, 0 errors, all verified |
| 2026-10-26 | Committed and pushed the hosted-state reconciliation and `scheduler_running` meta field; verified the new deploy | `main` at `8710ab2` | Hosted health and `/api/v1/meta` at `8710ab2aedce`: `data_mode=hybrid`, `llm_mode=hybrid`, `llm_live_ready=false`, `scheduler_enabled=true`, `scheduler_running=true`, five streams; `make check` 76 API + 8 web tests |
| 2026-10-26 | Stored user-supplied Gemini/Groq keys only in the gitignored local `.env` (mode `600`) and probed both providers with minimal calls | `.env` (untracked) | Gemini 3.5 Flash OK (~2.1s), Groq `gpt-oss-120b` OK (~0.5s); Render still lacks the keys, so hosted `llm_live_ready=false` |
| 2026-10-26 | Recorded user decisions on team data, Supabase password, video, and form filling; prepared the form-ready packet with placeholders | `DECISIONS.md`, `docs/SUBMISSION.md`, `docs/LIMITATIONS.md`, `README.md` | Team fields intentionally blank; password accepted for zero-real-user pilot; video placeholder; form packet prepared, not submitted |
| 2026-10-26 | Verified current hosted deploy and refreshed current-state docs | `main` after `b423e5b` | Hosted health at `b423e5b3a001`: `status=ok`, `database=ok`, `auth_mode=supabase`, `llm_mode=hybrid`, `llm_live_ready=false`, `data_mode=hybrid`, `scheduler_running=true`; design link `200` |
| 2026-10-26 | Found and fixed the paused APScheduler job: explicit `next_run_time=None` with `SCHEDULER_RUN_ON_START=false` left the job unscheduled | `apps/api/app/services/scheduler.py`, `health.py`, `meta.py`, `schemas.py`, `tests/test_scheduler.py`, `test_api_contract.py` | Local scheduler test proves `next_run_time` is armed for both `run_on_start` branches; `scheduler_next_run_at` added to health/meta; API tests 78 passed |
| 2026-10-26 | Pushed and deployed the scheduler arming fix; verified the hosted job is armed | `main` at `94c2a19`; hosted revision `94c2a19f91c4` | `/healthz` and `/api/v1/meta` both report `scheduler_next_run_at=2026-10-26T09:17:40Z`; `scheduler_running=true` |
| 2026-10-26 | Observed the first scheduled ingestion cycle on Render | `main` at `d1f285f`; hosted revision `d1f285f50e67` | GDELT `last_synced_at=2026-10-26T09:29:36.732196Z`, `mode=fixture_fallback`, 0 new; Federal Register `last_synced_at=2026-10-26T09:30:00.053271Z`, `mode=live`, 0 new due to dedupe; `scheduler_next_run_at` advanced to `2026-10-26T10:29:36.398084Z` |
| 2026-10-26 | Pushed the cycle-evidence and docs commits; verified the post-push Render deploy | `main` at `56df414`; hosted revision `56df4142eda8` | `/healthz` returned `status=ok`, `database=ok`, `scheduler_running=true`, and `scheduler_next_run_at=2026-10-26T10:44:54Z`; the docs-only deploy re-armed the interval |
| 2026-10-27 | User set `GEMINI_API_KEY` and `GROQ_API_KEY` on Render, saved, and redeployed; verified hosted live LLM readiness and one live pipeline run | Render environment (no repo secrets); `docs/GAP_ANALYSIS.md` | Health at revision `698773f1800d`: `llm_live_ready=true`, `scheduler_running=true`, next run `2026-10-27T13:08:49Z`; hosted `mode=live` run `e6fdcb6b-27a4-4fec-b261-45d357acb018`: 1 obligation, 1 risk, 2 actions, 0 errors, 1 verified, model rationale confidence `0.96`, `repair_attempts=0`; temporary records removed, counts restored to 20 signals / 21 obligations / 18 risks |
| 2026-10-27 | Reconciled current-state docs with verified hosted live inference | `README.md`, `DECISIONS.md`, `docs/*` | Documentation review; stale `llm_live_ready=false` claims removed; `make check` clean |
| 2026-10-27 | Reviewed PR #1 read-only and adapted only the selected parts: local Ollama routing with `LLM_LOCAL_ONLY`, fail-closed MCP Streamable HTTP/SSE, and structure-aware legal-heading chunking. Rejected the keep-warm workflow and the conflicting README hunk. | `apps/api/app/{agents/llm.py,api/v1/meta.py,core/config.py,mcp/server.py,rag/chunking.py}`, tests, `.env.example`, `Makefile`, docs | `make check` 97 API + 8 web; `make evals` 7/7; seed 14 evidence chunks; local `qwen2.5:3b` pipeline smoke 0 errors, `repair_attempts=1`, `needs_review`; MCP HTTP auth smoke |
| 2026-10-27 | Committed and pushed the PR #1 adaptation as `322bc24`; Render auto-deployed `322bc2456868` | `main` at `322bc24`; hosted runtime | `/healthz` returned `status=ok`, `revision=322bc2456868`, `llm_live_ready=true`, `scheduler_running=true`, next run `2026-10-27T14:24:07Z`; `/api/v1/meta` exposed `llm_local_enabled=false`, `llm_prefer_local=false`, `llm_local_only=false`; CI run `40511498824` passed |
| 2026-10-27 | Added repo-level attribution for PR #1: `CREDITS.md`, README credits link, and a co-authored credit commit; PR closed unmerged later that day | `CREDITS.md`, `README.md`, `docs/GAP_ANALYSIS.md`, `docs/BUILD_LOG.md` | Documentation review; attribution scope and omitted keep-warm/README hunk recorded |
| 2026-10-30 | Recorded the PR #1 closure and re-checked the public submission URLs before form work | `docs/GAP_ANALYSIS.md`, `CREDITS.md` | PR state `CLOSED`, not merged; Netlify `200`, Vercel `200`, GitHub `200`, hosted `/healthz` `status=ok` at revision `0f6e14e7e573` |
| 2026-10-30 | Recorded the preliminary deadline extension to 2026-11-20 and reset the internal target to 2026-11-19 | `README.md`, `DECISIONS.md`, `docs/SUBMISSION.md`, `docs/COMPETITION_CONTEXT.md`, `docs/GAP_ANALYSIS.md`, historical planning docs | User-confirmed extension; exact cutoff time to be confirmed in the portal |
| 2026-10-30 | Implemented P1-5: expanded the golden set to all 13 seeded signals and added adversarial verifier/coverage tests | `apps/api/app/services/evals.py`, `apps/api/tests/{test_agents,test_evals}.py`, `docs/EVALS.md`, `README.md`, `docs/{ARCHITECTURE,LIMITATIONS,SUBMISSION,DEPLOYMENT,PITCH_DECK}.md` | `make evals`: `golden-set-v2` 13/13, all five metrics `1.0`; `make check`: 106 API + 8 web tests |
| 2026-10-30 | Implemented P1-6: risk-level lineage endpoint, risk-detail panel, trace-ID persistence, report/audit links, regenerated web types | `apps/api/app/{schemas.py,services/risks.py,services/serializers.py,api/v1/risks.py,agents/pipeline.py,db/seed.py}`, `apps/api/tests/{test_lineage.py,test_api_contract.py}`, `apps/web/src/{components/risks/lineage-panel.tsx,app/(app)/risks/[id]/page.tsx,lib/api/hooks.ts,lib/api/types.ts,lib/api/schema.d.ts,messages/*.json}`, `docs/{API,ARCHITECTURE,LIMITATIONS}.md` | Local seeded lineage returns trace `demo-trace-2026-10-23` with source/signal/obligation/risk/evidence/actions/approval nodes and audit events; `make check` clean |
| 2026-10-31 | Committed and pushed P1-5/P1-6 as `2e95cd2`; verified CI and the Render auto-deploy | `main` at `2e95cd2`; hosted runtime | CI run `41173566580` passed; Render revision `2e95cd283d46`; `/healthz` `status=ok`, `database=ok`, `auth_mode=supabase`, `data_mode=hybrid`, `llm_live_ready=true`, `scheduler_running=true`; local seeded lineage route `200`/`404` re-verified |
| 2026-10-31 | Recorded a 2:45 captioned local walkthrough and prepared the YouTube upload package | `docs/assets/demo-walkthrough.mp4`, `docs/assets/demo-walkthrough-thumbnail.png`, `docs/DEMO_VIDEO.md`, `README.md`, `docs/SUBMISSION.md` | Local deterministic demo; no YouTube URL exists yet, so the form keeps a placeholder |
| 2026-10-31 | Executed and verified the Cloudflare quick tunnel for the local read-only MCP endpoint | `docs/MCP.md`, `Makefile`, local MCP HTTP server | Public HTTPS URL: `401` without `Authorization`, `200` with the bearer token, `tools/list` `200` with six tools; quick tunnel shut down after verification; no persistent public endpoint |
| 2026-11-20 | Implemented and verified PR #3: embedded DuckDB analytical warehouse module (`warehouse.py`), 3 OLAP views, Parquet export, endpoints under `/api/v1/warehouse` | `apps/api/app/db/warehouse.py`, `/api/v1/warehouse`, tests | `154 passed`; DuckDB snapshot, OLAP views (`risk_distribution`, `audit_integrity`, `supplier_exposure`), and ZSTD Parquet export verified |
| 2026-11-20 | Implemented and verified PR #2: multi-model local inference suite (Qwen 2.5 3B, Llama 3.2 3B, DeepSeek R1 1.5B, Gemma 2 2B) with role-based routing and benchmark log | `apps/api/app/agents/llm.py`, `scripts/smoke_local_models.py`, `docs/benchmarks/` | `make test-local-models` passed 4/4 against `ollama serve`; benchmark log committed to `docs/benchmarks/local_models_20261120_0751.md` |
| 2026-11-20 | Implemented and verified PR #4: split FastMCP into dedicated `chowkidar-risk` (:8765, 5 tools) and `chowkidar-evidence` (:8766, 5 tools) servers | `apps/api/app/mcp/{server.py,evidence_server.py}`, Makefile, tests | Resolved merge conflict; 11 dedicated MCP test cases passed |
| 2026-11-20 | Implemented and verified PR #5: Graph RAG with 1-3 hop supply-chain knowledge graph traversal (`/api/v1/search/graph`), Search UI toggle, and evidence MCP tool | `apps/api/app/rag/graph_rag.py`, `apps/web` Search tab, tests | `177 passed`; multi-hop traversal and entity fusion verified |
| 2026-11-20 | Implemented and verified PR #6: Playwright & DOM regulatory circular bulletin web scraper for Bangladesh Bank and EU notices | `apps/api/app/connectors/web_scraper.py`, `scripts/scrape_regulatory_bulletins.py`, Makefile, tests | `186 passed`; 9 dedicated scraper unit tests passed; `make scrape-bulletins` verified |
| 2026-12-10 | Merged PRs #7–#12: relevance triage, Fetch MCP client, contextual retrieval + semantic chunking + Gemini embeddings, preflight and safe hosted reset, pitch-first README, paced preflight | API, web, scripts, docs | Per-PR tests; paraphrase MRR@5 0.667 → 1.000 |
| 2026-12-10 | Merged PRs #13–#23: llama.cpp runtime, `CLAUDE.md` + `.mcp.json`, security headers/CSP, warehouse anomalies + D3 charts + `chowkidar-warehouse` MCP, signed webhooks + n8n, RSS/Atom + supplier import + document upload, optional Neo4j backend, Bengali UI and dates, honest scraper fallback labels, public `/docs` + SSE pipeline progress | API, web, infra, docs | `main` at `b5f5870`: API pytest 469 passed, 2 skipped; web Vitest 32 tests in 5 files; `make evals` 13/13. n8n and webhooks verified locally; Neo4j parity 24/24 locally; no llama.cpp benchmark yet |
| 2026-12-11 | Verified the hosted deploy and MCP host use; reconciled README and docs with the merged code | `README.md`, `docs/{LIMITATIONS,GAP_ANALYSIS,COMPETITION_CONTEXT,SUBMISSION,MCP,ARCHITECTURE}.md` | Render revision `b5f5870`; `/api/v1/public/status` `200`; `/docs` `200` in en and bn with no console errors; `make preflight ARGS="--expect-risks 8"` 25 passed, 1 warning (Vercel fallback timed out), 0 failed; hosted DB has 5 sources (RSS not yet hosted). Claude Code as MCP host: `dashboard_summary`, `search_evidence_with_graph` (14 nodes, 21 edges), `warehouse_status`, Fetch (`https://ustr.gov/rss.xml` fetched; a robots-disallowed gov.uk search URL refused) |
| 2026-12-12 | Hosted data cleanup: after a `pg_dump`, deleted 5 EUR-Lex signals that were scraper sample bulletins stored as live before PR #22 (audited `source.cleaned`), marked EUR-Lex `fixture_fallback`, and added the RSS and uploads sources with `scripts/ensure_sources.py` | hosted database; `docs/{LIMITATIONS,SUBMISSION,ARCHITECTURE,COMPETITION_CONTEXT}.md` | `make preflight` 26/26; hosted audit chain valid (155 events); signals 38 → 33, risks unchanged at 8 |
| 2026-12-20 | Full-project review (PRs #31–#38, incl. web auth refresh, audit, i18n and a11y fixes): dependency advisories patched; hosted approver could not decide approvals assigned to the seeded `.demo` address (fixed in the API, no data change); actions can no longer skip the approver; pipeline, security and honesty fixes; stale docs reconciled | `apps/api`, `apps/web`, `docs/`, `infra/render.yaml` | CI green on each PR; `make preflight` 26/26 on `fb27f4c`; hosted audit chain re-verified read-only (valid, 1361 events); hosted sources read-only: RSS live with 85 signals, Bangladesh Bank and UFLPA scraped live, EUR-Lex and GDELT on labelled `fixture_fallback`; 122 signals, risks unchanged at 8 |

---

## 9. Context recovery protocol

If the conversation is compacted or restarted:

1. Read this file completely.
2. Read `docs/LIMITATIONS.md`, `DECISIONS.md`, and `docs/SUBMISSION.md`.
3. Check `git status` and `git log --oneline -10`.
4. Check `/healthz` and the source rows for `last_sync_mode`.
5. Continue from the first `in_progress` or `open` P0 item; do not re-open completed work without evidence.
6. Update this file before ending the session.
