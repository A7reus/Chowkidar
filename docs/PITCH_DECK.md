# Chowkidar — 10-slide pitch outline

**Use:** preliminary submission deck, 3-minute pitch, or design source.
**Rule:** every slide must be supportable by the repo or a demo screenshot. Claim
only the implemented connectors with their honest labels: GDELT and US Federal
Register live API connectors, an RSS/Atom connector (seven government feeds),
and a web scraper for Bangladesh Bank, EUR-Lex and DHS/UFLPA whose sample
fallback is labelled `fixture_fallback`, never `live`; do not claim legal advice or customer traction that
does not exist. Hosted live inference is verified, but fallback remains possible.

---

## Slide 1 — Title

**Chowkidar**  
*See the risk. Approve the fix.*

Agentic compliance risk intelligence for export supply chains.

JU_StackMind · International AI Builders Congress 2026 · JusticeSphere AI →
Risk Sentinel

Visual: dark operations-console hero, Padma Apparel case file, live URL.

---

## Slide 2 — The problem

Export-focused SMEs face overlapping EU, US, and home-country rules, sanctions
and watchlists, buyer codes, and supplier incidents.

- Compliance work lives in spreadsheets and email.
- Rules change faster than small teams can track.
- Missed obligations mean shipment delays, penalties, and no defensible trail.
- Generic GRC tools produce dashboards, not evidence-backed decisions.

Visual: three-column “regulation / supplier signal / internal policy” collision.

---

## Slide 3 — The wedge

**Regulatory + supplier risk for export supply chains**, starting with
Bangladesh ready-made garments.

Why this wedge:

- Concrete, high-frequency obligations (CSDDD, UFLPA, Bangladesh Bank).
- Multi-tier supplier data is fragmented.
- Buyers demand evidence, not assurances.
- A focused workflow can be evaluated against real public texts.

---

## Slide 4 — The product

One workspace from signal to recorded human decision:

1. Monitor distinct streams.
2. Extract cited obligations.
3. Map exposure to company/supplier context.
4. Score deterministically.
5. Draft owned, dated remediation.
6. Verify evidence and guardrails.
7. Route material actions to a human approver.
8. Export an audit pack and keep a hash-chained log.

Visual: eight-step pipeline with human gate highlighted.

---

## Slide 5 — Product tour

Three screenshots:

- Dashboard: 13 signals, 8 risks, six source streams plus uploaded documents, agent run.
- Risk detail: evidence quote, citation, score breakdown, actions.
- Approval/audit: rationale, decision, hash-chain verification.

Caption: every number is from the seeded demo; every finding is synthetic.

---

## Slide 6 — AI architecture

- **LangGraph** state machine: ingest → triage → extract → map → score →
  remediate → verify → conditional repair → persist.
- **LiteLLM** fallback: Gemini 3.5 Flash → Groq `gpt-oss-120b` → optional Ollama;
  deterministic fallback and mock mode for reproducible judging.
- **Live ingestion:** GDELT + US Federal Register API connectors, an RSS/Atom
  connector (seven government feeds) and a DOM/Playwright web scraper for
  Bangladesh Bank, EUR-Lex and DHS/UFLPA, all with dedupe and honest `live` /
  `fixture_fallback` labels; the scraper returns labelled sample bulletins when
  a page cannot be read. Seeded demo signals are fixture excerpts.
- **Hybrid retrieval:** pgvector + Postgres FTS over cited chunks.
- **Verifier:** quote grounding, citation URL, prohibited-language and
  prompt-injection checks; one bounded evidence-repair cycle.
- **Human-in-the-loop:** role-gated approval, append-only audit chain.
- **Read-only MCP:** three servers (`chowkidar-risk`, `chowkidar-evidence`,
  `chowkidar-warehouse`) let other agents inspect evidence without mutating state.

Visual: architecture diagram from `docs/ARCHITECTURE.md`.

---

## Slide 7 — Evidence and trust

- Evidence-first: no quote → “insufficient evidence”, not a guess.
- Deterministic score, LLM for explanation only.
- Every material action is audited; the chain is verifiable.
- Reports include methodology and limitations.
- Not legal advice; human sign-off is mandatory.

Visual: risk detail crop + audit verify card + report page.

---

## Slide 8 — Evaluation

- 13/13 golden cases on the deterministic path.
- Five gates: extraction accuracy, citation coverage, verifier pass rate,
  no-legal-advice rate, priority agreement.
- 470 API tests (3 environment-dependent skips), 32 web unit tests, local
  Playwright smoke, and hosted production Playwright QA; Ruff/Pyright/ESLint/tsc
  clean.
- Honest limitation: small synthetic set; not a legal benchmark; live models and
  the repair loop are not scored here.

Visual: eval dashboard screenshot with a “demo-scale” caption.

---

## Slide 9 — Production path and moat

**Live:** Supabase email/password auth, local role mapping, durable Postgres
reports, rate limits, production login, settings, hosted QA, and runbook.
**Deployed and running:** GDELT + Federal Register live connectors, the web
scraper with labelled fallback, the RSS/Atom source (added 2026-12-12, not yet
synced on the hosted pilot), hybrid
modes, bounded repair loop, and scheduled ingestion. Federal Register live sync
and dedupe are hosted-verified; GDELT falls back under its public rate limit.
Hosted live inference is verified: `/healthz` reports `llm_live_ready=true`, and
a hosted `mode=live` pipeline run produced a model-generated rationale with
confidence `0.96`, 0 errors, and 1 verified risk. Deterministic fallback remains
available when a provider fails; provider keys are never committed.

**Next:** monitor hosted provider reliability and re-verify live inference after
environment changes, then tenant isolation/RLS, HttpOnly sessions, MFA/SSO,
external audit anchoring, human legal review, and design-partner pilots.

**Moat:** the evidence graph + approval/audit workflow + domain-specific
evaluation, not a generic chatbot.

Visual: “local demo → live single-workspace pilot → commercial SaaS” maturity
ladder with honest labels.

---

## Slide 10 — Ask / close

**Pilot ask:** one RMG exporter and one compliance reviewer for a 4-week pilot;
feedback on obligations, evidence quality, and approval workflow.

**Team:** JU_StackMind — AI/full-stack engineering + data engineering.

**Links:** GitHub, live production pilot, API docs, video.

**Close:** See the risk. Approve the fix.

---

## Design notes

- Palette: near-black navy, teal accent, amber for pending, rose for critical.
- Type: Space Grotesk for display; Inter for body.
- Use real screenshots, not invented dashboards.
- One idea per slide; no paragraph walls.
- Label synthetic-data pilot vs customer deployment on every relevant slide.
