# Chowkidar — Submission Packet

**Team:** JU_StackMind  
**Event:** International AI Builders Congress 2026  
**Track:** Idea to Unicorn  
**Domain:** JusticeSphere AI  
**Challenge:** Risk Sentinel  
**Deadline:** 2026-11-20, 11:59 PM GMT+6 (extended from 2026-10-31; confirm the exact cutoff in the portal)\
**Target submission:** 2026-11-19 (internal target; 2026-11-20 is the buffer)

---

## 1. One-liner

**Chowkidar is an agentic compliance risk sentinel for export supply chains: it monitors regulatory and supplier-risk streams, maps them to obligations, and turns them into evidence-backed remediation that a human approves.**

**Tagline:** *See the risk. Approve the fix.*

**Current data reality:** GDELT and the US Federal Register have live API
connectors. Bangladesh Bank, EUR-Lex and DHS/UFLPA pages are read by the
`web_scraper` connector (DOM + Playwright); when a page cannot be read it returns
built-in sample bulletins labelled `fixture_fallback`, never `live` (PR #22). An
`rss` connector reads seven government RSS/Atom feeds; its source was added to
the hosted pilot on 2026-12-12 with `apps/api/scripts/ensure_sources.py`; as of
2026-12-20 the scheduler syncs it live (85 signals), and the pipeline has not been
run over those signals. The hosted database has 7 sources, including RSS/Atom and
uploaded documents. All connectors dedupe and run under
a deployed scheduler, and the seeded demo signals are fixture excerpts. A
rate-limited GDELT run is labelled `fixture_fallback`, never reported as a
healthy live sync. Render runs
`DATA_MODE=hybrid`, and Federal Register live sync is hosted-verified. The
scheduler arming fix was verified at revision `94c2a19f91c4`, and the first
scheduled cycle fired at revision `d1f285f50e67`: GDELT `09:29:36Z`
(`fixture_fallback`, 0 new) and Federal Register `09:30:00Z` (`live`, 0 new due
to dedupe), with the next run advanced to `10:29:36Z`. Hosted LLM inference is
enabled and verified: on 2026-10-27 `/healthz` reported `llm_live_ready=true`,
and a hosted `mode=live` pipeline run produced a model-generated rationale with
confidence `0.96`, 0 errors, and 1 verified risk. Deterministic fallback remains
available when a provider fails; provider keys are never committed or shown in
the form.

---

## 2. What judges can verify

| Requirement | Where to verify |
|---|---|
| Two or more distinct data streams | `/sources` and `/signals` show Bangladesh Bank, EUR-Lex, UFLPA/DHS, GDELT, and the US Federal Register, with live/fixture/fallback labels; the RSS/Atom and uploads sources are present (hosted since 2026-12-12) |
| Bulk import | `/sources` "Bulk import" panel: document upload (`POST /api/v1/sources/uploads`, PDF/TXT/MD/HTML) and supplier CSV/XLSX import with dry run (`POST /api/v1/suppliers/import`) |
| Public system page | <https://ch0wkidar.netlify.app/docs> — no login; live status from `GET /api/v1/public/status` (aggregates only); English and Bengali |
| Live agent progress | Dashboard agent strip streams pipeline node events over Server-Sent Events (`GET /api/v1/pipeline/runs/{id}/events`); single API instance |
| Prioritized risk audit | `/dashboard`, `/risks`, and the PDF audit pack |
| Automated remediation | Risk detail shows proposed actions, owners, due dates, priorities |
| Human-in-the-loop approval | `/approvals`; approver/admin decision with rationale |
| Evidence and citations | Risk detail evidence quote + source URL; `/search` cited chunks |
| Knowledge Graph / Graph RAG | `/api/v1/search/graph` and Search UI Graph RAG toggle: 1-3 hop supply chain entity traversal fused with hybrid retrieval |
| Data warehouse & OLAP | `/api/v1/warehouse/summary`, `/query`, `/insights` and `/export`: in-process DuckDB columnar snapshots, 3 OLAP views, Parquet exports, and anomaly detection (z-score/Poisson spikes, IQR outliers, HHI concentration); D3 risk heat-map and supplier treemap on `/dashboard` |
| Local multi-model inference | 4-model Ollama suite (`qwen2.5:3b`, `llama3.2:3b`, `deepseek-r1:1.5b`, `gemma2:2b`) with role routing and benchmark log at `docs/benchmarks/local_models_20261120_0751.md` (4/4 passed); llama.cpp `llama-server` routed as a second runtime (unit-tested, no benchmark recorded yet) |
| Three read-only MCP servers | `chowkidar-risk` (:8765, 5 tools), `chowkidar-evidence` (:8766, 5 tools) and `chowkidar-warehouse` (:8767, 6 tools) over stdio and Streamable HTTP; registered with the official Fetch server in the project `.mcp.json` and used from Claude Code |
| Optional Neo4j graph backend | `GRAPH_BACKEND=neo4j`, `make graph-sync`, `make graph-parity` (24/24 locally); the hosted pilot uses Postgres |
| Webhooks and n8n (local) | `docs/AUTOMATION.md` verification log; `infra/n8n/workflows/stream-sync.json`; not enabled on the hosted pilot |
| Regulatory circular web scraper | `apps/api/app/connectors/web_scraper.py`, `scripts/scrape_regulatory_bulletins.py`, `make scrape-bulletins` (DOM table/card parsing and Playwright) |
| Data lineage | Risk detail "Data lineage" panel: source → signal → obligation → risk → evidence/actions/approvals, with trace ID and audit links |
| Auditability | `/audit` hash-chain verification (admin) |
| Quality evaluation | `/evals`, 13/13 golden cases, five metrics |
| Supabase email/password auth | `/login`; `/api/v1/auth/config`; role-gated routes |
| Durable hosted reports | PDF/JSON/Markdown downloads backed by Postgres |
| AI-agent build provenance | [`docs/BUILD_LOG.md`](BUILD_LOG.md), [`prompts/MASTER_PROMPT.md`](../prompts/MASTER_PROMPT.md) |
| Design artifact | [`docs/DESIGN.md`](DESIGN.md) (public GitHub link) |
| Validation kit | [`docs/VALIDATION.md`](VALIDATION.md) — evidence log honestly at 0 interviews |
| Not legal advice | API root, UI, reports, README, methodology resource |

- **Repository URL:** <https://github.com/A7reus/Chowkidar>
- **Live pilot URL:** <https://ch0wkidar.netlify.app/> — Netlify primary, verified with production browser QA: Supabase email/password auth, four managed accounts, demo login disabled, PDF generation/download, and viewer read-only access. Secondary fallback: <https://chowkidar-wheat.vercel.app/> (Vercel DNS may vary on some networks; see [`CLOUD_DEPLOYMENT_STATUS.md`](CLOUD_DEPLOYMENT_STATUS.md)).
- **API URL:** <https://chowkidar-api.onrender.com/>
- **Hosted access:** Supabase accounts use the emails `admin@chowkidar.app`, `analyst@chowkidar.app`, `approver@chowkidar.app`, and `viewer@chowkidar.app`. Passwords are held in the private, gitignored access note and must be supplied to judges only through the form's private access field or another controlled channel.
- **Production status:** live and verified as a production pilot. Netlify browser QA passed 2/2 at the previously verified revision `2bfaed71372c`: `/healthz` reports `auth_mode=supabase`, `demo_mode=false`, `database=ok`; admin and viewer flows passed; PDF generation/download matched SHA-256; reports use Postgres; viewer role restrictions returned `403`; and both web origins pass CORS preflight. This is a single-workspace pilot, not commercial SaaS readiness. **Render runs the hybrid environment; the hosted health check on 2026-10-27 reported the PR #1 feature deploy revision `322bc2456868` (`status=ok`, `database=ok`, `auth_mode=supabase`, `demo_mode=false`, `data_mode=hybrid`, `llm_mode=hybrid`, `llm_live_ready=true`, `scheduler_running=true`, `scheduler_next_run_at=2026-10-27T14:24:07Z`); later docs-only pushes may advance the reported revision without runtime change. This revision deploys the PR #1 adaptation; `/api/v1/meta` exposes `llm_local_enabled=false`, `llm_prefer_local=false`, and `llm_local_only=false`. Existing hosted evidence was not reseeded; no local model or MCP HTTP endpoint is hosted. The first scheduled cycle fired: GDELT `09:29:36Z` (`fixture_fallback`, 0 new) and Federal Register `09:30:00Z` (`live`, 0 new due to dedupe). Federal Register live sync, dedupe, GDELT fallback, and hosted pipeline runs are verified. Hosted live LLM inference is verified: a `mode=live` run produced a model-generated rationale with confidence `0.96`, 0 errors, and 1 verified risk; deterministic fallback remains available. On 2026-10-31, CI passed for `2e95cd2`, and Render auto-deployed revision `2e95cd283d46`; `/healthz` still reports `status=ok`, `database=ok`, `auth_mode=supabase`, `data_mode=hybrid`, `llm_live_ready=true`, and `scheduler_running=true`. This revision adds the authenticated risk-lineage endpoint and risk-detail panel; existing hosted evidence was not reseeded. On 2026-12-11 Render ran revision `b5f5870` (PRs #7–#23); `GET /api/v1/public/status` returned `200`, the public `/docs` page returned `200` in English and Bengali with no console errors, and `make preflight ARGS="--expect-risks 8"` reported 25 passed, 1 warning (the Vercel fallback URL timed out) and 0 failed. `INTERNAL_API_KEY`, `WEBHOOK_URLS` and `MCP_FETCH_ENABLED` are not set on Render, so internal automation routes return 404 and webhooks and Fetch enrichment are off there.**
- **Video URL:** `[PLACEHOLDER — recording ready locally; YouTube upload pending]` — a 2:41 captioned recording exists at [`docs/assets/demo-walkthrough.mp4`](assets/demo-walkthrough.mp4). The official form still needs a YouTube URL; no YouTube upload is claimed. See [`DEMO_VIDEO.md`](DEMO_VIDEO.md).

> The official form and MCP knowledge base both reward a public live demo and a 2–3 minute video. A local-only demo is not enough for maximum preliminary score. See [`COMPETITION_CONTEXT.md`](COMPETITION_CONTEXT.md) for the captured form, scoring signals, and the authoritative domain list.

---

## 3. Local judge runbook

```bash
cp .env.example .env
make setup
make services-up
make migrate
make seed
make api    # terminal 1
make web    # terminal 2
```

Open **http://localhost:3000** and choose any demo account.

### Hosted pilot accounts

The hosted login uses Supabase email/password, not the demo cards. The four
accounts follow the pattern `<role>@chowkidar.app`; the passwords are in the
private access note. A managed account cannot switch roles from the UI: role
changes are made by an administrator in the local `users` table. Local demo
accounts remain available for offline judging.

### Local demo accounts

| Role | Name | Email |
|---|---|---|
| Admin | Ayesha Rahman | `admin@chowkidar.demo` |
| Analyst | Rafiq Hasan | `analyst@chowkidar.demo` |
| Approver | Nusrat Jahan | `approver@chowkidar.demo` |
| Viewer | Imran Chowdhury | `viewer@chowkidar.demo` |

The local demo login page uses one-click accounts. Role switching in the app reissues a token and reloads so API authorization is exercised, not just hidden in the client. A production deployment instead shows email/password from `/api/v1/auth/config`.

### Seed baseline

```
1 company · 4 users · 8 suppliers · 7 sources (5 with seeded signals, plus the RSS/Atom and upload sources) · 13 signals
11 obligations · 8 risks (3 critical, 3 high, 1 medium, 1 low)
21 actions · 5 approvals (4 pending) · 12 audit events · 14 evidence chunks
```

---

## 4. Five-minute demo script

| Time | Screen | Say |
|---|---|---|
| 0:00–0:20 | Login | "Exporters face a moving wall of EU, US, and Bangladesh rules plus supplier risk. Chowkidar watches the streams, finds what applies, and prepares the fix for human approval. It is compliance risk intelligence, not legal advice." |
| 0:20–0:55 | Dashboard | "Padma Apparel is a fictional Gazipur RMG exporter. Thirteen signals produced eight cited risks: three critical, three high. Source health shows six streams plus uploaded documents, including live GDELT and Federal Register connectors with mode labels. The agent run explains what it ingested and produced, including any bounded repair." |
| 0:55–1:35 | Risk detail | "This US-bound order is critical. The score is deterministic: severity 4, likelihood 4, exposure 4. The exact UFLPA quote and citation are shown, the verifier is marked, and the proposed actions have owners and due dates." |
| 1:35–2:10 | Signals + graph | "Signals keep the raw source text. The graph maps the company to buyers, suppliers, obligations, and risks. Each node has an inspector; clicking a risk opens its evidence." |
| 2:10–2:50 | Approvals as approver | "As Nusrat, the approver, I review the rationale and record a decision. The API enforces the role and the decision writes an audit event. Nothing material happens without this gate." |
| 2:50–3:25 | Audit as admin | "The audit log is append-only and hash-chained. Verify recomputes every link. Ayesha, the admin, can inspect the before/after payload and the decision event." |
| 3:25–4:00 | Reports | "Generate a board-ready PDF audit pack, JSON, or Markdown. It contains the score method, evidence, actions, approvals, limitations, and the not-legal-advice boundary." |
| 4:00–4:30 | Search + evals | "Search returns cited source chunks, not generated answers. The evaluation page shows 13/13 golden cases and five gates: extraction, citation coverage, verifier pass, legal-advice guard, and priority agreement." |
| 4:30–5:00 | Close | "Chowkidar turns two or more streams into a ranked audit, a remediation plan, and a recorded human decision with a hash-chained trail. See the risk. Approve the fix." |

---

## 5. Submission-form copy

### Short description

Chowkidar is an agentic compliance risk sentinel for export supply chains. It monitors regulatory, sanctions, and news streams; extracts cited obligations; maps them to suppliers and controls; scores and prioritizes risk; drafts remediation; and requires human approval before material action.

### Problem

Export-focused SMEs and mid-market manufacturers face overlapping EU, US, and home-country rules, sanctions/watchlists, buyer codes, and supplier incidents. They often lack in-house legal/compliance capacity, so changes are tracked in spreadsheets and email. The result is missed obligations, shipment delays, buyer penalties, and no defensible audit trail.

### Solution

An evidence-first risk workspace:

1. Monitor at least two distinct streams.
2. Extract structured obligations with a verbatim quote and citation.
3. Map exposure to company, supplier, and policy context.
4. Score deterministically; use the LLM for rationale, not ranking.
5. Draft owned, dated remediation actions.
6. Verify evidence and guard against legal advice.
7. Route material actions to a named human approver.
8. Export a board-ready audit pack and keep a hash-chained log.

### AI architecture

- **LangGraph** state machine: ingest → triage → extract → map → score → remediate → verify → conditional repair → persist. Triage sets off-profile signals aside with recorded reasons. One bounded repair cycle re-retrieves verbatim evidence; unresolved risks remain `needs_review`. Node progress streams to the dashboard over SSE.
- **LiteLLM** routing: Gemini 3.5 Flash → Groq `gpt-oss-120b` → optional Ollama, then optional llama.cpp, or local-first/local-only. Verification/report calls prefer the Gemini Pro slot, which defaults to Gemini 3.5 Flash. `LLM_PREFER_LOCAL` keeps cloud fallback; `LLM_LOCAL_ONLY` excludes it.
- **Hybrid LLM mode** tries a live provider and falls back to the deterministic path; `/healthz` reports `llm_live_ready` honestly.
- **Deterministic mock mode** for reproducible judging.
- **Hybrid retrieval**: structure-aware legal-heading chunking with semantic splits inside long sections, LLM-written chunk context (contextual retrieval), and pgvector + Postgres full-text search with RRF over cited chunks. **Graph RAG** walks the relational supply-chain graph 1–3 hops; an optional Neo4j backend runs the same walk in Cypher (verified locally; hosted uses Postgres).
- **Verifier**: quote grounding, citation URL, prohibited-language, prompt-injection, and evidence checks.
- **Live ingestion**: GDELT + US Federal Register API connectors, a DOM/Playwright web scraper for Bangladesh Bank, EUR-Lex and UFLPA, and an RSS/Atom connector, with dedupe, mode labels, and an in-process APScheduler job. Document upload and supplier CSV/XLSX import feed the same tables.
- **MCP**: three read-only FastMCP servers (risk, evidence, warehouse) over stdio or Streamable HTTP/SSE; HTTP requires a bearer token by default. The API consumes the official Fetch MCP server (opt-in) to enrich a signal's source page. Claude Code was used as an MCP host for all four via `.mcp.json`.
- **Automation (local)**: signed outbound webhooks and an n8n workflow that drives key-protected internal routes; executed locally, not enabled on the hosted pilot.

### Why this team

JU_StackMind combines AI/full-stack engineering and data engineering. The build demonstrates the full path from source ingestion to evidence-grounded agent output, operational UI, role-gated approval, audit integrity, tests, evaluation, and deployment configuration.

### Next

Pilot with an RMG exporter and a compliance reviewer; monitor hosted provider reliability and re-verify live inference after environment changes; optionally enable the private Supabase Storage adapter; expand the golden set; add tenant isolation, HttpOnly sessions, MFA/SSO, and external audit anchoring. The first scheduled ingestion cycle and hosted live LLM inference are already verified.

---

## 6. Build provenance

- Base implementation produced by an AI coding agent from one frozen master prompt, v1.0.
- No iterative implementation prompts; subsequent work was QA, tests, and documentation.
- Full session record, manual changes, model names, and test evidence: [`docs/BUILD_LOG.md`](BUILD_LOG.md).
- Runtime prompt version: `2026-10-23.1` in `apps/api/app/agents/prompts.py`.
- Build-level classification is left to the submission form; this packet does not assert one beyond the evidence.

---

## 7. Known limitations

- **Live API connectors exist for GDELT and the US Federal Register; Bangladesh Bank, EUR-Lex, and DHS/UFLPA are scraped.** The scraper parses each portal's current markup heuristically and falls back to sample bulletins labelled `fixture_fallback`. The RSS/Atom feeds are general government newsrooms; the source was added to the hosted pilot on 2026-12-12. GDELT is externally rate-limited and falls back to fixtures with a `fixture_fallback` label. Render runs `DATA_MODE=hybrid`; Federal Register live sync and dedupe are hosted-verified.
- **Scheduled ingestion is implemented, deployed, and has fired once.** The in-process APScheduler job is enabled by `ENABLE_SCHEDULER=true` and `scheduler_running=true`. An arming bug left the job paused with `SCHEDULER_RUN_ON_START=false`; the fix was verified at revision `94c2a19f91c4`. The first scheduled cycle fired at revision `d1f285f50e67`: GDELT `last_synced_at=2026-10-26T09:29:36Z` (`fixture_fallback`, 0 new) and Federal Register `09:30:00Z` (`live`, 0 new due to dedupe), with the next run advanced to `10:29:36Z`. Because the scheduler is in-process, Render Free spin-down still pauses scheduled ingestion; production needs an always-on instance or an external scheduler. An n8n workflow was executed locally as such an external scheduler; it is not configured on the hosted pilot.
- The hosted app is a **single-workspace production pilot**, not demo mode: `AUTH_MODE=supabase`, `DEMO_MODE=false`, four provisioned accounts, demo login `403`. It is not a multi-tenant commercial deployment.
- Reports use Postgres on the hosted API, with private Supabase Storage as an optional adapter. Local `/tmp` reports are not durable.
- Rate limits are process-local; browser tokens are in local storage rather than HttpOnly cookies. The Supabase database password is weak but is accepted for this zero-real-user pilot; it is not a submission blocker and must be rotated before any real-user deployment.
- Netlify is primary; the Vercel secondary fallback has DNS variability on some networks. Use the documented edge-IP workaround or a custom domain if the fallback is needed.
- BGE-M3, RAGAS, Neo4j, n8n, webhooks, Ollama and llama.cpp are optional and not on the hosted pilot path. llama.cpp has no recorded benchmark yet. Docling and Phoenix are not wired in.
- Live pipeline progress (SSE) uses an in-process event bus and is correct only with a single API instance.
- Golden set is small and synthetic (13 cases, `golden-set-v2`). No real exporter data or accuracy benchmark. No customer interviews, LOIs, design partners, or revenue; the validation evidence log is at zero.
- No legal/compliance advisor reviewed the content. No legal advice is provided; every finding is a reviewable signal.
- A 2:41 captioned screen recording exists at [`docs/assets/demo-walkthrough.mp4`](assets/demo-walkthrough.mp4), but it has not been uploaded to YouTube. The form uses a clearly marked placeholder until a YouTube URL exists. The recording is a local deterministic demo, not the hosted Supabase deployment. The design artifact is [`DESIGN.md`](DESIGN.md), not a Figma file.
- Team-diversity facts are intentionally left blank by the user's decision. The team name `JU_StackMind` is the only confirmed team value; no diversity bonus is claimed.
- The official form has not been filled or submitted in this environment, and the portal session is not available here. The user approved filling it with placeholders for unknown or unfinished data on 2026-10-26; submission still requires separate explicit approval.

---

## 8. Asset checklist

- [x] Local build runs end to end.
- [x] Demo seed reproducible.
- [x] Screenshots in [`docs/assets`](assets).
- [x] README, architecture, deployment, MCP, and build log.
- [x] API tests, web tests, and Playwright smoke.
- [x] Docker image and Render/Netlify/Vercel configs.
- [x] GitHub remote and public repository URL.
- [x] Supabase project and database; migrated and seeded.
- [x] Render API deploy.
- [x] Netlify primary web deploy.
- [x] Vercel secondary web deploy.
- [x] Supabase Auth enabled with four provisioned accounts; demo login disabled.
- [x] Production-mode live URL verified through the hosted browser QA matrix against Netlify (2/2).
- [x] Hosted role restrictions, rate limiting, audit verification, report downloads, and mobile layout checked.
- [x] Durable reports verified across a Render redeploy with matching checksums.
- [x] CI green and local `make check` passing after the hosted fixes.
- [x] Live GDELT + Federal Register connectors, hybrid modes, scheduler, and bounded repair loop implemented and locally verified.
- [x] Hosted hybrid environment applied: `data_mode=hybrid`, `llm_mode=hybrid`, `llm_live_ready=true`, `scheduler_running=true`; Federal Register live sync and dedupe verified; GDELT fallback verified; hosted pipeline runs completed with 0 errors.
- [x] Scheduler arming bug fixed with a regression test; `scheduler_next_run_at` added to health/meta and verified on hosted revision `94c2a19f91c4`. The first scheduled cycle fired at revision `d1f285f50e67` (GDELT `09:29:36Z`, Federal Register `09:30:00Z`, next run `10:29:36Z`).
- [x] Gemini and Groq keys set in Render and the gitignored `.env`; both providers probed successfully without exposing the keys.
- [x] Hosted live LLM inference verified (`llm_live_ready=true`; hosted `mode=live` run produced a model-generated rationale with confidence `0.96`, 0 errors, and 1 verified risk).
- [x] Golden set expanded to 13 cases (`golden-set-v2`) covering every seeded signal; adversarial verifier tests added; `make evals` reports 13/13 and all five gates pass on the deterministic path.
- [x] Risk-lineage endpoint and risk-detail panel added (`source → signal → obligation → risk → evidence/actions/approvals → reports/audit`) with persisted trace IDs; deployed in revision `2e95cd283d46`.
- [x] Cloudflare quick tunnel executed and verified once on 2026-10-31 for the local read-only MCP endpoint (`401` without a token, `200` with it, six tools listed); the URL was ephemeral and is closed.
- [x] Finals PRs #7–#23 merged; `main` at `b5f5870` passes API pytest (469 passed, 2 skipped) and web Vitest (32 tests in 5 files); deployed on Render.
- [x] Review PRs #31–#38 merged on 2026-12-20; `main` at `09498a2` passes API pytest (542 passed, 3 environment-dependent skips) and web Vitest (41 tests in 7 files); hosted preflight 26/26.
- [x] Public `/docs` page live on Netlify (`200` in English and Bengali) with status from `GET /api/v1/public/status`.
- [x] `make preflight ARGS="--expect-risks 8"` on 2026-12-11: 25 passed, 1 warning (Vercel fallback timed out), 0 failed.
- [x] Claude Code used as an MCP host for `chowkidar-risk`, `chowkidar-evidence`, `chowkidar-warehouse` and Fetch through the project `.mcp.json`.
- [x] n8n workflow and signed webhooks executed locally (see [`AUTOMATION.md`](AUTOMATION.md)); not enabled on the hosted pilot.
- [ ] llama.cpp benchmark log recorded (`make test-llamacpp`).
- [x] RSS/Atom and uploads sources added to the hosted pilot on 2026-12-12 with `apps/api/scripts/ensure_sources.py` (no reset needed); the scheduler has since synced the RSS source live (85 signals as of 2026-12-20).
- [x] Validation kit with interview guide, LOI template, pricing hypotheses, and an honest zero-evidence log.
- [x] Design artifact [`DESIGN.md`](DESIGN.md) with wireframes, flows, tokens, and accessibility notes.
- [x] Two-to-three-minute captioned walkthrough recorded locally at [`docs/assets/demo-walkthrough.mp4`](assets/demo-walkthrough.mp4); upload package in [`DEMO_VIDEO.md`](DEMO_VIDEO.md).
- [ ] YouTube upload completed and URL linked in the form; the form packet still uses a placeholder.
- [ ] Team-diversity facts supplied; intentionally left blank by user decision, and no diversity bonus is claimed.
- [x] Public design link live (GitHub URL resolves; verified 2026-10-26).
- [x] Form-ready packet prepared with placeholders for unknown team/video data (section 10).
- [ ] Official form filled in the portal and submitted after separate explicit approval.

---

## 9. Team-data checklist (do not guess)

The official form asks for team information. On 2026-10-26 the user decided to
use `JU_StackMind` only and leave every other team field blank. These values are
**not invented**, and no team-diversity points are claimed:

| Field | Value | Status |
|---|---|---|
| Team name | JU_StackMind | known |
| Team size | _blank_ | **intentionally blank per user decision** |
| Member names and roles | _blank_ | **intentionally blank per user decision** |
| Team lead / contact | _blank_ | **intentionally blank per user decision** |
| NRB status (non-resident Bangladeshi) | _blank / prefer not to say_ | **intentionally blank; no bonus claimed** |
| Female team member(s) | _blank / prefer not to say_ | **intentionally blank; no bonus claimed** |
| Design link | `https://github.com/A7reus/Chowkidar/blob/main/docs/DESIGN.md` | live (verified 2026-10-26) |
| Video URL | `[PLACEHOLDER — recording ready locally; YouTube upload pending]` | **local recording exists; no YouTube URL claimed** |

If the form requires a value that is not known, leave it blank or use the
form's "prefer not to say" option. Do not fill a guess.

---

## 10. Official form fill packet (prepared, not submitted)

**Status:** The official form has **not** been opened, filled, or submitted. The
user approved filling it with placeholders for unknown or unfinished data on
2026-10-26, but submission requires a separate explicit approval. The portal
session is not available in this environment.

### 10.1 Short fields

| Form field | Ready-to-paste value |
|---|---|
| Project Name | `Chowkidar` |
| Elevator Pitch | Chowkidar is an agentic compliance risk sentinel for export supply chains: it monitors regulatory and supplier-risk streams, maps them to obligations, and turns them into evidence-backed remediation that a human approves. |
| Domain | `JusticeSphere AI` |
| Challenge | `Risk Sentinel` |
| YouTube Video | `[PLACEHOLDER — 2:41 recording ready locally; YouTube upload pending]` |
| GitHub Repository | `https://github.com/A7reus/Chowkidar` |
| Live Demo URL | `https://ch0wkidar.netlify.app/` |
| Secondary Live URL | `https://chowkidar-wheat.vercel.app/` (Vercel DNS varies on some networks) |
| API URL | `https://chowkidar-api.onrender.com/` |
| Figma / Design Link | `https://github.com/A7reus/Chowkidar/blob/main/docs/DESIGN.md` |
| Other Link 1 | `https://chowkidar-api.onrender.com/docs` (OpenAPI) |
| Other Link 2 | `https://github.com/A7reus/Chowkidar/blob/main/docs/ARCHITECTURE.md` |
| Other Link 3 | `https://github.com/A7reus/Chowkidar/blob/main/docs/MCP.md` |
| Access Note | Four hosted Supabase accounts (`admin@`, `analyst@`, `approver@`, `viewer@chowkidar.app`). Passwords are supplied privately through the form's access field or another controlled channel; demo login is disabled. |
| Team Name | `JU_StackMind` |
| Team Size | `[LEAVE BLANK — user decision]` |
| Member Names / Roles | `[LEAVE BLANK — user decision]` |
| Team Lead / Contact | `[LEAVE BLANK — user decision]` |
| NRB Member Bonus | `[LEAVE BLANK / PREFER NOT TO SAY — no bonus claimed]` |
| Female Member Bonus | `[LEAVE BLANK / PREFER NOT TO SAY — no bonus claimed]` |

### 10.2 Long-form copy

**Public Summary**

Chowkidar is a working, deployed compliance risk sentinel for export supply chains. It watches regulatory and supplier-risk streams, extracts cited obligations, maps them to a company's suppliers and controls, scores the resulting risk deterministically, and drafts owned remediation actions. A human approver must sign off before material action, and every material mutation writes a hash-chained audit event. The hosted pilot exposes six labelled streams (US Federal Register and GDELT live API connectors; Bangladesh Bank, EUR-Lex and UFLPA through a web scraper with labelled fallback; seven government RSS/Atom feeds, added on 2026-12-12 and synced live by the scheduler) plus uploaded documents, relevance triage, contextual and Graph RAG retrieval, Supabase email/password authentication, durable Postgres reports, a source-to-risk lineage view, live pipeline progress, and a public status page. Three read-only MCP servers, document and supplier import, an optional Neo4j backend, and webhook/n8n automation are built and tested; the automation and Neo4j were verified locally only. A deterministic thirteen-case golden set exercises every seeded signal. It is a single-workspace production pilot with synthetic data, not a commercial multi-tenant platform, and it does not provide legal advice.

**Problem Statement**

Export-focused SMEs and mid-market manufacturers face overlapping EU, US, and home-country rules, sanctions and watchlists, buyer codes, and supplier incidents. They often lack in-house legal and compliance capacity, so changes are tracked in spreadsheets and email. The result is missed obligations, shipment delays, buyer penalties, and no defensible audit trail. Generic chatbots do not solve this: they produce fluent answers without a reliable citation, an owner, a deadline, or a human decision record.

**Solution Description**

Chowkidar turns monitored signals into an evidence-first risk workflow. It (1) monitors at least two distinct streams; (2) extracts structured obligations with a verbatim quote and citation; (3) maps exposure to the company, suppliers, and policy context; (4) scores risk deterministically and uses the LLM for rationale rather than ranking; (5) drafts owned, dated remediation actions; (6) verifies quote grounding, citation presence, prohibited legal-advice language, and prompt-injection markers; (7) routes material actions to a named human approver; and (8) exports a board-ready audit pack with a hash-chained audit trail. A conditional repair step re-retrieves verbatim evidence once when verification fails; unresolved risks remain `needs_review` rather than being silently accepted.

**Data & AI Provenance**

The base product was built by an AI coding agent (OpenCode) from one frozen master prompt, v1.0, with no iterative implementation prompts; the build story, model names, manual changes, and test evidence are in `docs/BUILD_LOG.md`. Runtime AI uses LangGraph for the ingest → triage → extract → map → score → remediate → verify → conditional repair → persist workflow, LiteLLM for provider fallback, Gemini 3.5 Flash and Groq `gpt-oss-120b` on free tiers, and a deterministic mock path for reproducibility. Data comes from labelled streams: US Federal Register and GDELT have live API connectors with dedupe; Bangladesh Bank, EUR-Lex, and DHS/UFLPA are scraped, with sample fallback labelled `fixture_fallback`; seven government RSS/Atom feeds are read by an RSS connector (on the hosted pilot since 2026-12-12). GDELT is publicly rate-limited and is labelled `fixture_fallback` when it fails. The company, suppliers and seeded signals are synthetic. Hosted live inference is verified: `/healthz` reports `llm_live_ready=true`, and a hosted `mode=live` run produced a model-generated rationale with confidence `0.96`; deterministic fallback remains available when a provider fails. Provider keys are never committed. No fine-tuning, LoRA, or training-data pipeline was used.

**Tooling & IDE**

OpenCode (AI coding agent), Python 3.12 with `uv`, FastAPI, SQLAlchemy 2, Alembic, Postgres with pgvector, LangGraph, LiteLLM, LlamaIndex, Next.js App Router, TypeScript, pnpm, Tailwind CSS, shadcn-style components, TanStack Query, React Hook Form, Zod, Recharts, D3, React Flow, DuckDB, optional Neo4j, n8n (local automation), Docker, GitHub Actions, Supabase Auth/Postgres, Render, Netlify, and Vercel. Claude Code was used as an MCP host for the project's MCP servers. Tests use pytest, Vitest, and Playwright.

### 10.3 Structured-tab copy

| Tab / field | Ready-to-paste copy | Honest status |
|---|---|---|
| Prompt Strategy | The build used one frozen master prompt, v1.0, to generate the base in one pass. Runtime prompts are versioned (`2026-10-23.1`) and separated into extraction, rationale, and verification roles. Extraction returns JSON validated against a Pydantic obligation model with title, description, jurisdiction, obligation type, citation URL, and verbatim quote; the mapping step adds severity, likelihood, exposure, and rationale. The verifier checks quote grounding and prohibited language. We do not request or expose hidden chain-of-thought. | Implemented |
| Prompt Library | Public prompt artifacts: `prompts/MASTER_PROMPT.md` for the frozen build prompt and `apps/api/app/agents/prompts.py` for the versioned extraction, remediation, rationale, and verifier system prompts. Runtime prompt version is `2026-10-23.1`. No hidden chain-of-thought prompt is used or exposed. | Implemented |
| Token Optimization | Context is bounded by a six-signal live-pipeline limit, raw-text truncation, chunked evidence retrieval, and compact JSON outputs. Provider fallback and a 90-second per-provider cooldown avoid repeated timeout spend; one bounded repair cycle prevents unbounded retries. Mock mode is deterministic for repeatable judging. No prompt caching or fine-tuning is claimed. | Implemented |
| RAG & Retrieval | Chunking is structure-aware: new chunks start at recognized legal headings (`Article`, `Section`, `Chapter`, `Part`, `Annex`, `Schedule`, `Rule`, `Title`, `§`) and carry document, jurisdiction, and section prefixes; long sections are split semantically where sentence-embedding distance jumps. Each chunk gets an LLM-written context (contextual retrieval), with a recorded template fallback when the model call fails. Retrieval uses Postgres pgvector plus full-text search with reciprocal rank fusion and lexical reranking; hosted embeddings are `gemini-embedding-001`. Graph RAG fuses retrieval with a 1–3 hop walk of the relational supply-chain graph; an optional Neo4j backend runs the walk in Cypher (24/24 parity locally; hosted uses Postgres). Paraphrase MRR@5 rose from 0.667 to 1.000 on 5 queries over 14 chunks. No late interaction or LLM-extracted knowledge graph. | Implemented; small retrieval eval |
| AI-DLC Process | The base was built by OpenCode from a single frozen master prompt; subsequent work was QA, tests, deployment, and documentation rather than iterative implementation prompts. Persistent decision, gap-analysis, build-log, and limitations files preserve context across sessions. Changes were verified with API/web tests, lint, type-checking, local smoke tests, and hosted browser QA. | Implemented |
| AI Build Story | The base was generated by OpenCode from one frozen master prompt, v1.0, in a single implementation pass; later changes were QA, deployment, tests, and documentation. The prompt, build log, manual-change list, model names, and test evidence are public in `prompts/MASTER_PROMPT.md` and `docs/BUILD_LOG.md`. No iterative prompt-by-prompt generation is claimed. | Implemented |
| Agent / Orchestration | LangGraph runs a typed state machine: ingest → triage → extract → map → score → remediate → verify → conditional repair or persist. The verifier routes only unresolved risks into one bounded repair cycle that re-retrieves verbatim evidence. Database tools persist obligations, risks, actions, evidence links, and audit events. Material actions still require a human approval; the agent cannot approve its own work. | Implemented |
| Fine-Tuning / Adaptation | No fine-tuning, LoRA, instruction tuning, or training-data curation was used. Adaptation is through prompt and JSON-schema design, deterministic risk scoring, verifier rules, and a thirteen-case golden evaluation set. Fine-tuning on real exporter data is future work and is not claimed. | Not implemented |
| Evaluation and Quality | The evaluation page runs thirteen golden cases and five gates: extraction, citation coverage, verifier pass, legal-advice guard, and priority agreement. On `main` at `09498a2` the API suite has 542 passing tests (3 environment-dependent skips) and the web suite 41 Vitest tests in 7 files, plus lint, type-checking, Playwright e2e, local smoke tests, a 25-check hosted preflight, and hosted browser QA. The golden set is small and synthetic; there is no real-world accuracy benchmark. | Implemented with disclosed limits |
| Guardrails / Safety / Privacy | PII is redacted before LLM and verifier processing; raw source text remains stored for evidence. Outputs are checked for prohibited legal-advice language and prompt-injection markers; every risk must carry a verbatim quote and citation. Mutations are role-gated and audited with a SHA-256 hash chain. The browser never receives provider or service-role keys. The product is decision support, not legal advice, and a human approves material actions. | Implemented |
| Tunneling Usage | A Cloudflare quick tunnel was executed and verified once on 2026-10-31 to publish the local read-only MCP endpoint over HTTPS. Over the public URL, `initialize` returned `401` without `Authorization`, `200` with the bearer token, and `tools/list` returned the six read-only tools. The quick-tunnel URL was ephemeral and was shut down after verification; it is not the hosted demo URL and no persistent public MCP endpoint exists. The hosted pilot itself uses Netlify (primary), Render (API), and Vercel (secondary fallback), not a tunnel. | Verified once for local MCP; ephemeral only; no persistent endpoint |
| Local Environment Publishing | A Cloudflare quick tunnel published the local MCP HTTP endpoint for a one-time verification on 2026-10-31, then was shut down. The public product demo is the hosted Netlify app, not a tunnel. No ngrok, Tailscale Funnel, localtunnel, bore, Serveo, Pagekite, or Codespaces port forwarding is used, and no tunnel URL is offered to judges as a live endpoint. | One-time local verification; no persistent published environment |
| Data Quality | Signals use a normalized schema, source and jurisdiction labels, `(source_id, external_id)` dedupe, mode labels (`live`, `fixture`, `fixture_fallback`), and sanitized source errors. Fixture fallback is visibly degraded, never reported as a healthy live sync. The seed is reproducible and the golden set is source-grounded. Source licensing, fixture provenance, and freshness expectations are disclosed in `docs/DATA_SOURCES.md`; there is no enforced freshness SLO or formal terms review. | Implemented with disclosed limits |
| Data Sources & Governance | Labelled streams: US Federal Register and GDELT live API connectors; Bangladesh Bank/EUR-Lex/DHS-UFLPA scraped with labelled sample fallback; seven government RSS/Atom feeds (on the hosted pilot since 2026-12-12); uploaded documents and imported supplier registries with provenance in the audit log. Signals are normalized with source, jurisdiction, date, URL, raw text, and mode; dedupe uses `(source_id, external_id)`. Postgres stores signals and pgvector chunks; raw text is retained for evidence. Licensing, fixture provenance, and freshness expectations are disclosed; no formal terms review or enforced SLO. | Implemented with disclosed limits |
| Privacy and Compliance | The pilot has no real customer data. Hosted auth uses Supabase email/password with local role mapping; reports are stored in Postgres, with private Supabase Storage as an optional adapter. Rate limits are process-local. There is no SOC 2, GDPR certification, legal review, or multi-tenant isolation claim. | Pilot boundary |
| Lineage and Observability | The risk detail page shows a source → signal → obligation → risk → evidence/actions/approvals → reports/audit lineage view backed by `GET /api/v1/risks/{id}/lineage`. Each pipeline-created risk persists its agent-run `trace_id` in risk metadata; seeded risks use the fixture run trace. Every risk links to its source URL, verbatim quote, and evidence chunk. Agent runs record workflow, mode, prompt version, routing, repair attempts, and verification outcomes; source records expose last sync mode, count, and sanitized error. Material mutations append hash-chained audit events. Hosted Sentry/Phoenix/OpenLineage tracing is not enabled. | Implemented with disclosed gaps |
| MCP Usage | **Built:** three read-only FastMCP servers, `chowkidar-risk` (:8765, 5 tools), `chowkidar-evidence` (:8766, 5 tools, including Graph RAG) and `chowkidar-warehouse` (:8767, 6 tools: DuckDB status, OLAP views, anomalies, score statistics), with three prompts and three resources, over stdio or Streamable HTTP/SSE. HTTP/SSE fail closed: `CHOWKIDAR_MCP_HTTP_TOKEN` is required, and `--allow-unauthenticated` is loopback-only. They call the REST API, so the API must be running. **Used:** the API is an MCP client of the official Fetch server (stdio) for `POST /signals/{id}/enrich`, opt-in and SSRF-guarded. The project `.mcp.json` registers all four servers; Claude Code was used as the host and called `dashboard_summary`, `search_evidence_with_graph` (14 nodes, 21 edges for "SinoFab UFLPA ownership"), `warehouse_status`, and Fetch (it fetched `https://ustr.gov/rss.xml` and refused a gov.uk search URL disallowed by robots.txt). No hosted MCP endpoint; Fetch enrichment is off on the hosted pilot. | Built and used locally; Fetch in product path (opt-in) |
| Outbound APIs & Integrations | Public OpenAPI docs; a public read-only status endpoint (`GET /api/v1/public/status`, aggregates only); HMAC-SHA256-signed outbound webhooks (`risk.created`, `approval.decided`, `pipeline.completed`, `webhook.test`) for Slack, Teams or any HTTPS receiver; key-protected `/api/v1/internal` routes for external schedulers; the Fetch MCP client; three read-only MCP servers. Webhooks and internal routes were verified locally against a local receiver and are off on the hosted pilot (`WEBHOOK_URLS` and `INTERNAL_API_KEY` unset). No third-party write integration. Supabase is the auth/database provider; Render and Netlify are hosting. | Implemented; automation verified locally only |
| Agent Frameworks | LangGraph is the only agent framework used. CrewAI, AutoGen, OpenAI Swarm, and similar frameworks are not used. | Implemented |
| AI Models Used | Gemini 3.5 Flash through LiteLLM for extraction and rationale; Groq `gpt-oss-120b` as the fallback provider; an optional Ollama path; and a deterministic mock path for reproducible runs. Hosted live inference is verified (`llm_live_ready=true`; a hosted `mode=live` run produced a model-generated rationale with confidence `0.96`), with deterministic fallback when a provider fails. | Implemented and hosted-verified |
| Local / Open-Source LLMs | The Ollama adapter supports a 4-model local suite (`qwen2.5:3b`, `llama3.2:3b`, `deepseek-r1:1.5b`, `gemma2:2b`) with role routing (extraction, reasoning, triage), smoke-tested and benchmarked with 4/4 passing at `docs/benchmarks/local_models_20261120_0751.md`. llama.cpp `llama-server` is a second local runtime (`LLAMACPP_ENABLED`, OpenAI-compatible, `make test-llamacpp`); its routing is unit-tested, but no llama.cpp benchmark has been recorded yet. `LLM_PREFER_LOCAL` is local-first with cloud fallback; `LLM_LOCAL_ONLY=true` is the hard no-cloud path with either runtime. No local model runs on the hosted pilot. BGE-M3 embeddings and Docling are optional and not on the hosted path. | Ollama implemented and benchmarked locally; llama.cpp routed, not benchmarked; not hosted |
| Frontend AI Tools | None. The web UI was built directly with Next.js, TypeScript, Tailwind CSS, and shadcn-style components; no Lovable, v0, Bolt.new, Cursor, or canvas tool was used. | Honest zero |
| Workflow Automation Tools | LangGraph and the in-process APScheduler run the agent workflow and hosted scheduled ingestion. An **n8n** workflow (`infra/n8n/workflows/stream-sync.json`, [`AUTOMATION.md`](AUTOMATION.md)) lists live sources, syncs each through the key-protected internal routes, runs the pipeline once and can notify; it was imported and executed with the n8n CLI against a local API (`status: success`). Its 6-hour schedule trigger was loaded but not observed firing, and n8n is not configured on the hosted pilot. Zapier, Make, Airflow, Temporal, Dagster, Prefect, and Windmill are not used. | LangGraph + APScheduler hosted; n8n executed locally |
| Cost & Performance | Runs on free tiers: Render API (512 MB, sleeps after idle), Supabase Free Postgres/Auth, Netlify/Vercel Hobby, and Gemini/Groq free tiers. Live pipeline is bounded to 6 signals; scheduler interval is 60 minutes; LLM timeout is 25s with a 90s provider cooldown. No cost dashboard, latency SLO, or production capacity claim. | Pilot boundary |
| Build Level | Working deployed production pilot: single workspace, Supabase auth, durable reports, live Federal Register ingestion, GDELT fallback, and human approval. Not a commercial multi-tenant SaaS. | Honest classification |
| Publicly Hosted Environment | Netlify primary web, Render API, Supabase Auth/Postgres; Vercel secondary fallback with DNS variability. Render free sleeps after about 15 minutes, so the first request can take 30–60 seconds. The hosted service is a single-workspace production pilot, not multi-tenant SaaS. | Live pilot |

### 10.4 Fields that must not be guessed

- **Team size, member names/roles, team lead, NRB status, female-member status:**
  leave blank or use "prefer not to say." The user chose this on 2026-10-26.
- **YouTube URL:** the 2:41 recording is ready locally, but leave the
  placeholder until it is uploaded to YouTube and the URL resolves. Do not link
  the local MP4 as if it were a YouTube upload, and do not link an unrelated
  video. Upload metadata is in [`DEMO_VIDEO.md`](DEMO_VIDEO.md).
- **Hosted live inference:** verified on 2026-10-27. `/healthz` reported
  `llm_live_ready=true`, and a hosted `mode=live` pipeline run produced a
  model-generated rationale with confidence `0.96`, 0 errors, and 1 verified
  risk. The wording above reflects that evidence; fallback remains available
  when a provider fails.
- **Fine-tuning, local models, external MCP integration, tunneling:** record the
  honest status above. Fine-tuning is not used. External MCP use is the opt-in
  Fetch enrichment and Claude Code as a local MCP host; do not claim Claude
  Desktop, Cursor or a hosted MCP endpoint. Local models run locally only (no
  local model is configured on Render; default 7B not pulled), and llama.cpp has
  no recorded benchmark. The Cloudflare quick tunnel was
  executed and verified once on 2026-10-31 for the local read-only MCP endpoint,
  but the URL was ephemeral and is closed; do not present it as a live demo or
  claim a persistent public MCP endpoint. Do not check boxes for unimplemented
  capabilities.

### 10.5 Portal fill order (save draft, do not submit)

Use this sequence so the required Story fields exist before the Proof and Prompt
Library tabs unlock.

| Step | Portal field / tab | Source in this packet |
|---:|---|---|
| 1 | Project Name | `Chowkidar` |
| 2 | Elevator Pitch | Section 10.1 |
| 3 | Public Summary | Section 10.2 |
| 4 | Problem Statement | Section 10.2 |
| 5 | Solution Description | Section 10.2 |
| 6 | Data & AI Provenance | Section 10.2 |
| 7 | Tooling & IDE | Section 10.2 |
| 8 | YouTube Video | Use the uploaded YouTube URL once it exists; until then leave the placeholder. Upload package: [`DEMO_VIDEO.md`](DEMO_VIDEO.md) |
| 9 | Demo / Live Links | Netlify primary, GitHub, API docs, design link; Vercel secondary |
| 10 | Domain | `JusticeSphere AI` |
| 11 | Challenge | `Risk Sentinel` |
| 12 | Team | `JU_StackMind` only; leave all other fields blank |
| 13 | **Save draft** | Required before Proof / Prompt Library tabs unlock |
| 14 | Proof and Prompt Library tabs | Section 10.3 structured-tab copy |
| 15 | AI-Native Build and Data Lifecycle tabs | Section 10.3 structured-tab copy |
| 16 | Review completeness | Stop here; **do not click Submit** without separate explicit approval |

### 10.6 Video upload package

The 2:41 captioned walkthrough is ready at
[`docs/assets/demo-walkthrough.mp4`](assets/demo-walkthrough.mp4), with a
1280×720 thumbnail at
[`docs/assets/demo-walkthrough-thumbnail.png`](assets/demo-walkthrough-thumbnail.png).
Title, description, tags, settings, and post-upload steps are in
[`DEMO_VIDEO.md`](DEMO_VIDEO.md). It was recorded locally against the
deterministic demo, not the hosted Supabase deployment. The official form's
YouTube field stays on the placeholder until the upload exists.

**Stop condition:** filling the form is approved, but submission is not. Do not
click the final Submit button, and do not treat a saved draft as a submitted
entry.
