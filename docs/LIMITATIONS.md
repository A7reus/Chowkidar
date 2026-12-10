# Chowkidar — Limitations

**Last updated:** 2026-12-10 (finals update below; sections 1–n are from 2026-10-27)

**Status:** Honest inventory, first written for the preliminary submission. This file takes
precedence over any optimistic wording elsewhere.

Chowkidar is a working, seeded pilot with a live Supabase-authenticated
deployment. It is not a commercial SaaS, a live regulatory feed, or a substitute
for legal counsel. The list below records what is **not** built, what is **not
enabled**, and what is **pilot-only**, so judges and future maintainers can
calibrate the claims.

## Finals update (2026-12-10)

These items were added after the preliminary round in PRs #7–#10. Each is built
and tested, and each becomes live on the hosted pilot only once its PR is merged
and deployed.

- **Relevance triage is rule-first.** The weighted term lists are hand-written
  for an apparel exporter. The model reviews only borderline cases, and only in
  live mode; otherwise borderline signals follow the rules. A new company profile
  needs new term lists, and the rules can miss a relevant notice that uses none
  of the listed words.
- **Contextual retrieval depends on quota.** On the Gemini free tier, Gemini
  3.5 Flash allows **20 requests per model per day**. Chunks whose context
  call fails keep the template header and record `contextual_fallback`;
  `make refresh-evidence` fills them in later, and local Ollama can write them.
  On the seeded corpus, 8 of 14 contexts came from Gemini and 6 from local
  `qwen2.5:3b`.
- **Semantic chunking rarely fires on the seeded corpus.** Sections no longer
  than the chunk size stay whole, and most demo excerpts are short.
- **The retrieval eval is small.** MRR@5 rose from 0.667 to 1.000 on 5
  paraphrase queries over 14 chunks. That shows the effect but is not a
  benchmark.
- **Hosted embeddings call Gemini at query time.** If the call fails, search
  falls back to hash vectors and reports `mode=mock`, while stored vectors stay
  Gemini, so vector ranking degrades and full-text search carries the result.
- **Fetch MCP enrichment is opt-in** (`MCP_FETCH_ENABLED=false` by default).
  It respects robots.txt, so some regulators refuse it (federalregister.gov
  returned `502`). The fetched text is stored beside the evidence and is not
  used for extraction.
- **The hosted reset is manual.** `make reset-hosted` replaces all pilot data,
  including the audit log, after a typed host confirmation. Take a backup first.

> **Current hosted state (2026-10-27):** live connectors, hybrid modes, the
> bounded repair loop, and the scheduler are deployed and enabled on Render.
> `/healthz` reports `data_mode=hybrid`, `llm_mode=hybrid`,
> `llm_live_ready=true`, and `scheduler_running=true`, with
> `scheduler_next_run_at=2026-10-27T14:24:07Z` at the PR #1 feature deploy
> `322bc2456868`. Later docs-only pushes may advance the reported revision
> without runtime change. The PR #1 adaptation is deployed in that revision;
> `/api/v1/meta` reports `llm_local_enabled=false`, `llm_prefer_local=false`, and
> `llm_local_only=false`. Existing hosted evidence was not reseeded, and no
> local model or MCP HTTP endpoint is hosted.
>
> The scheduler job was found paused when `SCHEDULER_RUN_ON_START=false`; the
> arming fix was verified at revision `94c2a19f91c4`, and the first scheduled
> cycle fired at revision `d1f285f50e67`: GDELT `2026-10-26T09:29:36Z`
> (`fixture_fallback`, 0 new), Federal Register `09:30:00Z` (`live`, 0 new due
> to dedupe), next run advanced to `10:29:36Z`. Every deploy resets the
> interval. Render Free spin-down still pauses the in-process scheduler.
> Federal Register live sync and dedupe are hosted-verified; GDELT reports
> `fixture_fallback` under its public rate limit. Hosted live LLM inference is
> verified: a `mode=live` pipeline run produced a model-generated rationale with
> confidence `0.96`, 0 errors, and 1 verified risk. Deterministic fallback
> remains available when a provider fails. The selected PR #1 adaptation (local
> Ollama routing, MCP HTTP/SSE, structure-aware chunking) is deployed in revision
> `322bc2456868`; existing hosted evidence was not reseeded. Local Ollama is not
> configured on Render, and MCP HTTP is not exposed as a hosted service.

---

## 1. Live deployment status

- **The hosted app is a production pilot, not demo mode.**
  `https://ch0wkidar.netlify.app/` is the primary origin and runs against
  `AUTH_MODE=supabase` and `DEMO_MODE=false`. Email/password login, token
  refresh, local-role mapping, demo lockout, and four provisioned pilot accounts
  are live. Demo login returns `403`. Netlify production browser QA passed 2/2;
  `https://chowkidar-wheat.vercel.app/` remains a secondary fallback.
- **The hosted pilot is still a single-workspace deployment.** It has no
  multi-tenancy, RLS, MFA, SSO, or customer administration. It is not a
  commercial production environment.
- **Durable report storage is active on the hosted API.** New reports use
  Postgres (`STORAGE_BACKEND=database`) and survived an API redeploy with
  matching checksums. A private Supabase Storage adapter exists but is not
  enabled.
- **Render Free sleeps** after inactivity; the first request can take 30–60
  seconds. **Supabase Free can pause**; it must be restored before a demo.
  Because the scheduler is in-process, Render spin-down also pauses scheduled
  ingestion; use an always-on instance or an external scheduler for production.
- **The secondary Vercel fallback still has DNS variability on some networks.**
  On 2026-10-24 the default resolver sometimes returned unreachable Vercel edge
  IPs. Netlify is now primary, so this affects only the fallback path. The Render
  web fallback returned `502` and is not a reliable backup yet.
- **The Supabase database password is still weak.** This is accepted for the
  zero-real-user pilot and is not treated as a submission blocker; rotate it
  before any real-user or multi-tenant deployment.
- **No YouTube video or completed submission form** exists yet. A 2:45 captioned
  local walkthrough exists at
  [`assets/demo-walkthrough.mp4`](assets/demo-walkthrough.mp4); it is a local
  deterministic demo, not a hosted recording, and the YouTube upload is pending.
  The design artifact is [`DESIGN.md`](DESIGN.md), not a Figma file. The form
  packet is prepared with placeholders; the portal has not been filled or
  submitted in this environment.

## 2. Data and connectors

- **Live connectors and scrapers are implemented alongside fixtures.**
  `GDELT` and the `US Federal Register` have real key-free REST connectors, and `web_scraper`
  provides DOM table/card parsing and Playwright headless Chromium automation for regulatory
  bulletins (such as Bangladesh Bank circulars), with dedupe by `(source_id, external_id)`,
  structure-aware evidence chunking, and honest mode labels. EUR-Lex and DHS/UFLPA still replay
  fixture data. The catalog in [`DATA_SOURCES.md`](DATA_SOURCES.md) distinguishes
  wired connectors from design targets.
- **Hybrid mode is implemented, but GDELT is externally rate-limited.** The
  public GDELT endpoint enforces roughly one request every five seconds and
  returned `429`/rate-limit HTML during local verification. Hybrid mode retries
  once, then falls back to fixtures and labels the run `fixture_fallback` with
  `status=degraded`. A hard `DATA_MODE=live` failure returns `502` and is never
  reported as a healthy live sync.
- **Scheduled ingestion is implemented, deployed, and has fired once.** The
  in-process APScheduler job runs when `ENABLE_SCHEDULER=true`; it is disabled
  in the local demo but enabled on Render (`scheduler_running=true`). An arming
  bug—passing `next_run_time=None` explicitly with
  `SCHEDULER_RUN_ON_START=false`—left the job paused. The fix omits that
  argument, is covered by `apps/api/tests/test_scheduler.py`, and exposes
  `scheduler_next_run_at` in `/healthz` and `/api/v1/meta`. The first scheduled
  cycle fired on 2026-10-26 at revision `d1f285f50e67`: GDELT
  `last_synced_at=2026-10-26T09:29:36Z` (`fixture_fallback`, 0 new) and Federal
  Register `09:30:00Z` (`live`, 0 new due to dedupe), with the next run advanced
  to `10:29:36Z`. Render Free spin-down still pauses the scheduler, so reliable
  production ingestion needs an always-on instance or an external scheduler.
  n8n remains optional and is not the pilot path.
- **No licensing or terms review** for source ingestion, redistribution, or
  storage. This must precede a real deployment.
- **Rate-limit handling and connector observability are minimal.** The source row
  stores `last_sync_mode`, `last_signal_count`, `last_synced_at`, and a sanitized
  `last_error`; there is no per-connector latency/cost dashboard or replay
  protection beyond external-ID dedupe.
- **Lineage is a database read-model, not full APM.** The risk detail page shows
  source → signal → obligation → risk → evidence/actions/approvals → reports and
  audit events, with the pipeline `trace_id` persisted in risk metadata. There is
  no OpenTelemetry/OpenLineage export, distributed tracing, or cost/latency
  dashboard; Sentry and PostHog remain optional and not configured on the hosted
  pilot.
- **No internal document ingestion pipeline in the demo.** The evidence corpus
  is seeded; Docling/PDF parsing is optional and not on the demo path.
- **The company, suppliers, seeded signals, and quotes are synthetic.** They are
  not allegations about real entities. The product labels the seeded data as a
  demo. Live Federal Register/GDELT rows are real public documents but are
  retrieved for a fictional company scenario.

## 3. AI and evaluation

- **Hybrid mode is implemented, deployed, and hosted-verified.** Local hybrid
  runs completed with Gemini 3.5 Flash and Groq `gpt-oss-120b`; the hosted
  service reports `llm_mode=hybrid` and `llm_live_ready=true`. On 2026-10-27 a
  hosted `mode=live` pipeline run produced a model-generated rationale with
  confidence `0.96`, 0 errors, and 1 verified risk. Deterministic fallback
  remains the safe path when providers fail, and provider keys are never
  committed.
- **Provider reliability is variable.** Gemini 3.8 Flash timed out locally and
  Gemini Pro Latest had zero free-tier quota; the defaults now use Gemini 3.5
  Flash. A 90-second per-provider cooldown prevents repeated timeouts. This is
  not a production SLA.
- **Local Ollama runs a 4-model suite locally, not on hosted infrastructure.**
  `OLLAMA_ENABLED=true` adds Ollama to the fallback chain; `LLM_PREFER_LOCAL=true`
  tries it first; `LLM_LOCAL_ONLY=true` hard-disables cloud providers. A 4-model
  suite (`qwen2.5:3b`, `llama3.2:3b`, `deepseek-r1:1.5b`, `gemma2:2b`) with role-based
  routing (extraction, reasoning, triage) was benchmarked with 4/4 passing at
  [`docs/benchmarks/local_models_20261120_0751.md`](benchmarks/local_models_20261120_0751.md).
  No local model runs on Render, and latency/quality benchmarks are machine-specific.
- **MCP is read-only and split into two servers outside the product path.**
  Ten tools, two prompts, and two resources are available across `chowkidar-risk` (:8765)
  and `chowkidar-evidence` (:8766) over stdio or Streamable HTTP/SSE. HTTP requires
  `CHOWKIDAR_MCP_HTTP_TOKEN` by default; `--allow-unauthenticated` is
  loopback-only. No external MCP server is integrated, and the pipeline does not
  call MCP. A Cloudflare quick tunnel was executed and verified once on
  2026-10-31 (`401` without a token, `200` with it, tools listed), but the
  URL was ephemeral and is closed. There is no persistent public MCP endpoint,
  and the hosted pilot does not expose MCP.
- **Chunking is structure-aware; Graph RAG is relational.** The chunker is deployed in
  revision `322bc2456868`; existing hosted evidence was not reseeded. New chunks
  start at recognized legal headings (`Article`, `Section`, `Chapter`, `Part`,
  `Annex`, `Schedule`, `Rule`, `Title`, `§`) and store a section path. Graph RAG
  is implemented via `apps/api/app/rag/graph_rag.py` fusing hybrid retrieval with
  1-3 hop supply chain graph traversal (`/api/v1/search/graph`). The graph walks
  Postgres entities and foreign keys; obligation-to-policy links are inferred from
  shared keywords and flagged `inferred`. Neo4j is not used in the default path.
- **Embedded DuckDB warehouse is an in-process analytical snapshot.**
  `apps/api/app/db/warehouse.py` snapshots operational tables into columnar views
  with sandboxed SQL and ZSTD-compressed Parquet exports. It produces plain Parquet
  files, not transactional Delta Lake or Apache Iceberg tables.
- **The bounded repair loop is deterministic and narrow.** It re-retrieves a
  verbatim quote and a citation once; it does not rewrite the risk, change the
  score, or call another model. One local smoke run still left a risk in
  `needs_review` after repair, which is the intended honest outcome when the
  evidence cannot be grounded.
- **The golden set is thirteen hand-built synthetic cases.** The 13/13 result
  measures pipeline contract compliance and citation grounding across the seed
  set, not generalization to unseen regulations.
- **Expected priorities and keywords were authored with the mock outputs.** This
  is not an independent legal or model-quality benchmark.
- **No human legal/compliance labels.** No advisor reviewed the content or the
  priorities.
- **No adversarial corpus.** Prompt-injection markers and prohibited-language
  checks exist, but there is no broad red-team evaluation.
- **No live embeddings or reranker.** `EMBEDDING_MODE=mock` and deterministic
  vectors are the default. BGE-M3 and reranking are not installed/benchmarked.
- **RAGAS, Phoenix, and Docling are optional and not on the demo path.**
- **No model cost/latency benchmark** for live mode, and no per-provider
  reliability history.
- **The verifier reduces risk; it does not prove correctness.** A human remains
  responsible for every material decision.

## 4. Security and identity

- **No multi-tenant isolation or Postgres RLS.** The pilot has one workspace and
  one local `users` table. Do not put unrelated customers in one deployment.
- **Browser tokens are stored in local storage** by the current Zustand client.
  A hardened deployment should use HttpOnly, SameSite cookies with CSRF
  protection and a short access-token lifetime.
- **Rate limits are process-local.** They work for one Render instance but do not
  coordinate across replicas; a shared Redis/Postgres limiter is backlog.
- **No MFA, SSO, organization management, invitation email flow, or password
  reset UI.**
- **No external anchoring of the audit hash chain.** The chain is append-only and
  verifiable inside the application/database; a database administrator could
  rewrite both data and hashes.
- **No formal security audit, penetration test, or DLP system.** PII redaction is
  pattern-based and incomplete.
- **No secrets manager.** Platform environment variables are the current store.
- **No CSRF protection** because the current API uses bearer tokens, not cookies;
  this changes if cookies are adopted.
- **No per-user audit of report downloads** beyond the authenticated request and
  standard application logs.

## 5. Operations

- **Single API instance.** No horizontal scaling, queue-backed pipeline, or
  idempotency keys for concurrent runs.
- **No production monitoring/alerting.** Sentry and PostHog are optional and not
  configured. There are no SLOs, paging, or dashboards.
- **No tested backup/restore schedule** for the free Supabase project. The
  runbook documents manual `pg_dump`/`pg_restore`, not an automated policy.
- **No load test.** Rate limits and database pool settings are sized for a demo,
  not measured traffic.
- **No zero-downtime migration process.** The container runs migrations on boot;
  a destructive migration needs a maintenance plan.
- **No incident response team or on-call rotation.** The runbook is
  single-maintainer guidance.

## 6. Product and UX

- **One seeded company and one scenario.** No onboarding, company creation,
  supplier import, or document upload in the demo.
- **No billing, plans, quotas, or customer administration.**
- **No real email delivery** (notifications, invitations, password reset).
- **English + Bengali UI chrome only.** Legal source text and generated reports
  remain in English; translation quality is not evaluated.
- **Accessibility was not audited** (keyboard-only, screen reader, contrast,
  reduced motion). Basic semantic HTML and labels exist.
- **Mobile was smoke-checked, not fully designed.** The primary target is a
  desktop compliance workspace.
- **Chromium was the primary browser test target.** Firefox/Safari were not
  exhaustively verified.
- **PDF output is a generated audit pack, not a designed legal document.**
- **No Figma source is linked.** [`DESIGN.md`](DESIGN.md) is the design artifact
  and the public GitHub link is the substitute.

## 7. Legal, compliance, and ethics

- **Not legal advice.** The product provides risk intelligence and reviewable
  signals; it does not determine liability or guarantee compliance.
- **No lawyer or compliance advisor reviewed the content, disclaimers, or
  scenario.** This is an accepted constraint for the preliminary round.
- **No privacy policy, terms of service, DPA, or data-retention policy** for real
  users.
- **No data-residency review** beyond the current Supabase/Render/Netlify/Vercel regions.
- **Supplier-risk signals can harm reputations if treated as findings.** The UI
  uses signal/risk/needs-review language and requires human verification, but
  this is not a complete due-process safeguard.
- **No independent fairness/bias audit.** The scenario and golden set can encode
  coverage and language bias.

## 8. Evaluation and submission

- **No real users, design partners, revenue, or letters of intent.** The
  validation kit exists in [`VALIDATION.md`](VALIDATION.md), but the evidence log
  records `0 interviews`, `0 LOIs`, and `0 paying customers`.
- **No measured accuracy on real exporter data.**
- **No final public demo video.** [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md) is ready;
  the form packet uses a clearly marked placeholder.
- **No Figma file.** [`DESIGN.md`](DESIGN.md) is the design artifact and the
  public GitHub link is the substitute.
- **Team-size, NRB, and female-member facts** are intentionally left blank by
  the user's 2026-10-26 decision. No diversity bonus is claimed.
- **No legal review of the submission copy.**
- **The official form has not been filled or submitted in this environment.**
  The portal session is unavailable. The user approved filling it with
  placeholders for unknown or unfinished data, but submission requires a
  separate explicit approval. See [`SUBMISSION.md`](SUBMISSION.md) section 10.

## 9. What “production-ready” means here

It means the master-prompt production path is **live and verified**: Supabase
email/password auth, local role authorization, demo lockout, durable report
storage, rate limits, settings, hosted browser QA, and operational
documentation. It does **not** mean commercial SaaS readiness, validated legal
accuracy, live coverage for all five streams, hosted local-model inference, or a
security certification. Hosted cloud LLM inference is verified separately; the
remaining gaps are listed above rather than hidden.
