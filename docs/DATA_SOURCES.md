# Chowkidar — Data Sources & Ingestion Notes

**Last updated:** 2026-12-20 (status line and connector table; the catalog below dates from 2026-10-26)

**Status:** Six monitored streams plus uploaded documents. GDELT and the US Federal Register have live API connectors; the `rss` connector reads seven government RSS/Atom feeds (on the hosted pilot since 2026-12-12; synced live there by the scheduler, 85 signals as of 2026-12-20); the `web_scraper` connector reads the Bangladesh Bank, EUR-Lex and DHS/UFLPA pages and, when a page cannot be read or parsed, returns built-in sample bulletins labelled `fixture_fallback` (hybrid) or `live_failed` (live), never `live`. On the hosted pilot EUR-Lex currently falls back (see [`LIMITATIONS.md`](LIMITATIONS.md#2-data-and-connectors)). The seeded demo signals are fixture excerpts. `DATA_MODE=hybrid` is implemented and hosted-enabled; Federal Register live sync and dedupe are hosted-verified. `DATA_MODE=live` is implemented but externally rate-limited for GDELT; a hard failure is surfaced as `live_failed`. The scheduler fired its first hosted cycle on 2026-10-26; GDELT fell back to fixtures and Federal Register returned 0 new signals due to dedupe.

**Purpose:** Track source access, reliability, licensing, and demo usage. Update as connectors are tested.

---

## 1. Source strategy

Chowkidar needs **at least two distinct external data streams** plus internal company documents.

| Stream | Examples | Demo role |
|---|---|---|
| Regulatory changes | Federal Register, EUR-Lex, Bangladesh Bank, BGMEA, Department of Environment, NBR | Detect new obligations and map them to policies/suppliers |
| Risk signals | GDELT news, OpenSanctions, UFLPA entity list | Detect supplier/counterparty risk and trigger due diligence |
| Internal documents | Supplier list, policies, contracts, audit reports | Provide the company context for mapping and remediation |

**What is actually wired:** six distinct streams plus user uploads. GDELT, the US Federal Register, RSS/Atom government newsroom feeds, and web-scraped regulatory circulars have real connectors in `apps/api/app/connectors/`, with normalization, dedupe by `(source_id, external_id)`, evidence chunking, and honest mode labels. Bangladesh Bank, EUR-Lex and UFLPA/DHS pages are read by the `web_scraper` connector (DOM + Playwright), with fixture replay and labelled sample-bulletin fallback; EUR-Lex currently falls back on the hosted pilot. The seed contains 13 signals across the original five streams; the RSS source and the "Uploaded documents" source start empty and unsynced. Analysts can also upload PDF/TXT/Markdown/HTML documents and import a supplier registry (CSV/XLSX), see §2.4a. The catalog below distinguishes implemented connectors from design targets; it is not a claim that every listed API is called.

**Live connector & scraper contract**

| Connector | Endpoint / Source | Key | Normalized fields | Known limits |
|---|---|---|---|---|
| `federal_register` | `https://www.federalregister.gov/api/v1/documents.json` | none | document number, title, abstract, publication date, URL, agencies | Filters by trade/supply-chain terms; 8 relevant rules in a local run |
| `gdelt` | `https://api.gdeltproject.org/api/v2/doc/doc` | none | article URL, title, seen date, domain, source country, language | Public rate limit ~1 request / 5 s; returns `429` and rate-limit HTML; hybrid mode falls back to fixtures |
| `web_scraper` | Bangladesh Bank circulars, EUR-Lex and DHS/UFLPA pages | none | external_id, title, summary, raw_text, url, jurisdiction, severity, date, circular_no | DOM HTML table/card parser (`beautifulsoup4`) with optional Playwright headless Chromium; CLI: `scripts/scrape_regulatory_bulletins.py` (`make scrape-bulletins`). A page that cannot be read or parsed yields built-in sample bulletins labelled `fixture_fallback`/`live_failed`, never `live` |
| `rss` | Seven public government RSS 2.0 / RSS 1.0 / Atom feeds (GOV.UK, UK OFSI, US CBP, USTR, European Commission), stored on the `trade_feeds` source; `RSS_FEED_URLS` overrides | none | external_id, title, summary, url, jurisdiction, severity, published date, feed label | Parsed with `defusedxml`; byte cap `RSS_MAX_BYTES`; `RSS_MAX_ITEMS_PER_FEED` per sync; one failing feed does not hide the others. General newsrooms, so many items are left to triage |
| `upload` | `POST /api/v1/sources/uploads` ("Uploaded documents" source) | bearer (analyst/admin) | external_id `upload:<sha256>`, title, raw text, jurisdiction, upload provenance | Not synced; filled only by uploads. PDF text layer (no OCR), TXT, Markdown, HTML; see §2.4a |

**Ingestion modes**

- `fixture`: replay the local fixture; label the run `fixture`.
- `hybrid`: try the live connector; on failure, replay the fixture and label the run `fixture_fallback` with `status=degraded` and a sanitized `last_error`.
- `live`: try the live connector; on failure, record `mode=live_failed`, `status=error`, and return `502` from the sync route.

The in-process APScheduler job calls the same service path when `ENABLE_SCHEDULER=true`. n8n is optional and is not the pilot path.

---

## 2. Source catalog

### 2.1 Regulatory sources

| Source | Jurisdiction | Access | Demo use | Fallback |
|---|---|---|---|---|
| **Federal Register API** | US | REST/JSON, no key, documented API | Fetch recent rules/notices; extract obligations | Cached JSON snapshot |
| **EUR-Lex** | EU | RSS/SPARQL/HTML; public | Fetch CSDDD/CSRD/AI Act updates; extract obligations | Cached HTML/PDF snapshot |
| **Bangladesh Bank circulars** | BD | HTML pages; public | Curated snapshot of 3–5 circulars | Static JSON |
| **BGMEA/BKMEA notices** | BD | HTML pages; public | Curated buyer/labour compliance notices | Static JSON |
| **Department of Environment** | BD | HTML pages; public | Curated environmental clearance notices | Static JSON |
| **NBR** | BD | HTML pages; public | Curated tax/VAT notices | Static JSON |
| **ILO NATLEX** | Global | HTML/API; public | Labour law references | Static JSON |
| **SEC EDGAR** | US | REST/JSON, no key, user-agent required | Future: corporate filings/ownership | Cached JSON |
| **World Bank Open Data** | Global | REST/JSON, no key | Future: macro risk indicators | Cached JSON |

### 2.2 Risk signal sources

| Source | Type | Access | Demo use | Fallback |
|---|---|---|---|---|
| **GDELT** | Global news | REST/JSON, no key | Supplier labour/environmental/financial signals | Cached article list |
| **Trade & labour RSS/Atom feeds** | Government newsrooms (UK, US, EU) | RSS 2.0 / Atom, no key | Forced-labour, sanctions and trade notices; see §3 | Bundled snapshots of two feeds (`data/fixtures/feeds/`) |
| **OpenSanctions** | Sanctions/PEP | API; free tier/API key for some datasets | Screen suppliers/buyers | Cached entity list |
| **UFLPA Entity List** | Forced labour | Public CSV/HTML | Check supplier/factory against list | Static CSV |
| **OFAC SDN** | Sanctions | Public CSV/HTML | Screen counterparties | Static CSV |
| **UN Consolidated List** | Sanctions | Public XML/HTML | Screen counterparties | Static XML |
| **EU Sanctions Map** | Sanctions | Public HTML | Jurisdiction risk context | Static JSON |

### 2.3 Internal documents (synthetic for demo)

| Document | Format | Contents | Label |
|---|---|---|---|
| Supplier list | CSV | 40 suppliers, country, tier, factories, certifications | Synthetic |
| Policies | PDF/DOCX | 12 policies: labour, environment, procurement, sanctions, whistleblowing | Synthetic |
| Contracts | PDF | 6 contracts: buyer, supplier, logistics | Synthetic |
| Audit reports | PDF | 3 reports with findings and corrective actions | Synthetic |
| Buyer codes | PDF/HTML | 6 buyer codes of conduct (public templates) | Public/synthetic mix |
| Risk register | CSV | Prior risks, owners, status | Synthetic |

> Clearly label synthetic data in the UI and demo. Do not attribute fabricated allegations to real companies.

### 2.4a User uploads and bulk import (implemented)

Analysts and admins can add data that no feed carries, from the Sources page
or the API (`docs/API.md`, "Bulk import"):

| Intake | Formats | Result | Dedupe / upsert |
|---|---|---|---|
| Document upload | PDF (text layer, via `pypdf`; no OCR), TXT, Markdown, HTML | One signal (`signal_type=document`) under the **Uploaded documents** source, with evidence chunks built by the same contextual chunker as connector signals; optional pipeline run for that signal | SHA-256 of the bytes is the external id: the same file never creates a second signal |
| Supplier registry | CSV, XLSX (first sheet) | Rows created/updated in `suppliers`, with a per-row report (created/updated/unchanged/rejected + reason) and a dry-run mode | Case-insensitive name + country |

The original files are not stored; only extracted text and provenance
(filename, sha256, size, detected type, uploader) are kept. Every upload and
import writes an audit event.

### 2.4 Licensing and terms review

This is a **pilot disclosure**, not a legal opinion. No source license or terms
review has been completed. The table records what is known and what must be
checked before a real deployment.

| Source | Access and terms | Redistribution / storage | Review status |
|---|---|---|---|
| US Federal Register API | Public REST/JSON endpoint; no key | Store document metadata, URL, and short verbatim quotes; link to the official document | Public API; formal terms review pending |
| GDELT DOC 2.0 API | Public endpoint; roughly one request every five seconds | Store article URL, title, and short evidence quotes; do not redistribute article bodies | Public endpoint; GDELT terms and article rights review pending |
| Bangladesh Bank circulars | Public HTML pages | Curated fixture snapshot only; link to the official page | Fixture-backed; scraping/redistribution review pending |
| EUR-Lex | Public HTML/RSS/SPARQL | Curated fixture snapshot only; link to the official document | Fixture-backed; reuse terms review pending |
| DHS/UFLPA Entity List | Public CSV/HTML | Curated fixture snapshot only; link to the official list | Fixture-backed; list-version tracking pending |
| Synthetic company documents | Generated for the demo | Safe to display with the synthetic-data label | No third-party rights |

**Rules for the pilot:** store the minimum text needed for evidence, preserve the
source URL and retrieval time, do not republish full third-party articles, and do
not treat a public endpoint as permission for unrestricted redistribution. A
real deployment needs a source-by-source terms review and a retention policy.

---

## 3. Access and reliability notes

### Federal Register API
- Base: `https://www.federalregister.gov/api/v1/`
- No API key required; be polite with rate limits.
- Useful endpoints: `/documents.json`, `/documents/{id}.json`.
- Filter by agency, type, publication date.
- Cache responses; store raw JSON and parsed text.
- **Implemented:** the connector requests recent `RULE` documents matching a term, filters by trade/supply-chain keywords at word boundaries, and normalizes the result. A local run returned 8 relevant rules; a second run created 0 new signals because of external-ID dedupe.

### RSS / Atom feeds
- Connector: `apps/api/app/connectors/rss.py` (key `rss`), seeded as the
  **Trade & labour feeds (RSS/Atom)** source (`stream_key=trade_feeds`).
- Parses RSS 2.0, RSS 1.0 (RDF) and Atom 1.0 with `defusedxml`: DTDs, entity
  expansion ("billion laughs") and external entities (XXE) are refused.
  Responses are streamed with a byte cap (`RSS_MAX_BYTES`), the shared
  timeout and the generic `LIVE_CONNECTOR_USER_AGENT`.
- Each entry becomes a `news` signal; the external id is a hash of the
  entry's `guid`/`id` (or link), so re-syncs and the same story in two feeds
  dedupe on `(source_id, external_id)`. HTML in summaries is stripped and
  double-encoded entities are decoded. Severity uses the shared keyword rules.
- One failing feed does not hide the others: the run stays `live`, the
  source is marked `degraded`, and `last_error` names the failing feeds. Only
  when every feed fails does the run fail (or fall back in hybrid mode).
- Fixture mode parses two bundled snapshots through the same parser
  (`data/fixtures/feeds/cbp_forced_labor.rss.xml`,
  `govuk_modern_slavery.atom.xml`, captured from the live feeds on
  2026-12-10).
- Feeds are general newsroom feeds, so many entries are unrelated to the
  company; the pipeline's triage step sets those aside before extraction.
- `RSS_FEED_URLS` replaces the seeded list without a database change.

Seeded feeds (each returned HTTP 200 with a valid feed from the development
machine on 2026-12-10):

| Label | Jurisdiction | Format | URL |
|---|---|---|---|
| GOV.UK news: "forced labour" | UK | Atom | `https://www.gov.uk/search/news-and-communications.atom?keywords=%22forced+labour%22` |
| GOV.UK news: "modern slavery" | UK | Atom | `https://www.gov.uk/search/news-and-communications.atom?keywords=%22modern+slavery%22` |
| UK OFSI (financial sanctions) | UK | Atom | `https://www.gov.uk/government/organisations/office-of-financial-sanctions-implementation.atom` |
| US CBP: trade – forced labor | US | RSS 2.0 | `https://www.cbp.gov/rss/trade/forced-labor` |
| US CBP: trade | US | RSS 2.0 | `https://www.cbp.gov/rss/trade` |
| USTR press releases | US | RSS 2.0 | `https://ustr.gov/rss.xml` |
| European Commission press corner | EU | RSS 2.0 | `https://ec.europa.eu/commission/presscorner/api/rss?language=en` |

Candidates checked and not used: US DOL newsroom and ILAB feeds (`403` to
automated clients), US State Department press feed (`403`), Business &
Human Rights Resource Centre (bot challenge), ILO and DG Trade feed URLs
tried (`404` or HTML, not a feed), and the EU press corner `policyarea`
filter (`400`).

A local live sync against all seven feeds created 33 signals (five per feed,
four for the CBP forced-labour feed, one cross-feed duplicate removed); an
immediate re-sync created 0.

### EUR-Lex
- Public; RSS feeds and SPARQL endpoint.
- HTML/PDF documents can be parsed.
- Some pages are large; use targeted document IDs.
- Cache PDFs/HTML; store document version and effective date.

### GDELT
- Base: `https://api.gdeltproject.org/api/v2/doc/doc`
- Query by keyword/entity; JSON output.
- Results can be noisy; deduplicate and classify relevance.
- **Implemented:** the connector normalizes article URL/title/seen date/domain/country, dedupes by stable URL hash, and assigns a keyword-based severity.
- **Rate limit:** the public endpoint enforces roughly one request every five seconds and may return `429` with an HTML rate-limit page. The connector retries once after five seconds; if it still fails, hybrid mode labels the run `fixture_fallback` and `status=degraded`. Do not poll it aggressively. A production deployment should use a scheduled, low-frequency query or a licensed feed.

### OpenSanctions
- API: `https://api.opensanctions.org/`
- Some datasets require an API key; check terms.
- Use for entity screening, not as a sole source of truth.
- Store match score, dataset, and evidence URL.

### UFLPA / OFAC / UN lists
- Public downloads; check update frequency.
- Store list version/date and hash.
- Use exact/fuzzy matching with human review.

### Bangladesh sources
- HTML pages may change; use curated snapshots for the demo.
- Store source URL, retrieval date, and quote.
- Do not scrape aggressively; respect robots/ToS.

---

## 4. Source registry schema

| Field | Description |
|---|---|
| `id` | UUID |
| `name` | Human-readable name |
| `type` | regulator, sanctions, news, internal |
| `jurisdiction` | US, EU, BD, global |
| `url` | Base URL |
| `cadence` | hourly, daily, weekly, manual |
| `active` | Boolean |
| `auth` | none, api_key, oauth |
| `connector_key` | `fixture`, `gdelt`, or `federal_register` |
| `connector_config` | JSON: query/term, timespan, max records, document type |
| `last_sync_at` | Timestamp |
| `last_sync_mode` | fixture, live, fixture_fallback, live_failed |
| `last_signal_count` | New signals created by the last run |
| `last_error` | Sanitized error, or null |
| `last_status` | success, partial, failed |
| `notes` | Licensing/ToS notes |

---

## 5. Ingestion pipeline

1. **Fetch:** HTTP client with retries, timeouts, user-agent, rate limits.
2. **Store raw:** object storage/S3 or Postgres JSONB; hash for dedup.
3. **Parse:** HTML/PDF → structured text; preserve headings/articles.
4. **Clean:** normalize whitespace, encoding, language; deduplicate.
5. **Chunk:** semantic/variable chunking by section.
6. **Embed:** BGE-M3/OpenAI/Cohere.
7. **Extract:** obligations/entities with citations.
8. **Index:** pgvector + BM25 + graph.
9. **Monitor:** detect changes via hash/diff.
10. **Log:** source, timestamp, status, latency, errors.

---

## 6. Data quality checks

- Required metadata present (source, URL, date, jurisdiction).
- Document hash unique.
- Text length within bounds.
- Citation quote exists in source text.
- Entity resolution confidence above threshold.
- No PII in external LLM payloads.
- Source freshness within SLA.
- Duplicate rate below threshold.
- Language detection correct.
- Broken links flagged.

### 6.1 Freshness expectations (pilot)

There is **no enforced freshness SLO** in the pilot. The scheduler is the
supported path, and each source row exposes `last_synced_at`, `last_sync_mode`,
`last_signal_count`, and a sanitized `last_error`. The table below is an
operational target, not a guarantee.

| Stream | Intended cadence | Stale warning after | Current evidence |
|---|---|---|---|
| US Federal Register | Every scheduler interval (60 min) | 6 hours | Hosted manual sync verified `mode=live`; first scheduled cycle fired `2026-10-26T09:30:00Z` with 0 new signals due to dedupe |
| GDELT | Every scheduler interval (60 min) | 6 hours | Hosted sync returned `fixture_fallback` under the public rate limit; retry/backoff only |
| Bangladesh Bank | Manual fixture refresh | 30 days | Fixture-backed; no live connector |
| EUR-Lex | Manual fixture refresh | 30 days | Fixture-backed; no live connector |
| DHS/UFLPA | Manual fixture refresh | 30 days | Fixture-backed; no live connector |

A stale source is visible in the sources UI but does **not** currently block a
pipeline run or trigger an alert. Do not describe the pilot as having automated
freshness enforcement. The scheduler is in-process, so Render Free spin-down
also pauses scheduled ingestion; an always-on instance or external scheduler is
required for reliable production freshness.

### 6.2 Current quality metrics (pilot)

| Check | Current result | Boundary |
|---|---|---|
| Dedupe | Implemented on `(source_id, external_id)`; a second Federal Register sync created 0 new signals | Live connector only; fixture replay is separate |
| Citation coverage | `1.0` on 7 synthetic golden cases | Demo-scale; not a real-world accuracy benchmark |
| Verifier pass rate | `1.0` on 7 synthetic golden cases | No adversarial corpus or human legal labels |
| Priority agreement | `1.0` on 7 synthetic golden cases | Expected bands are engineering labels |
| Freshness | Visible `last_synced_at`; scheduler armed | No enforced SLO or alerting |
| Source licensing | Disclosure table added | No formal terms review; required before real deployment |
| PII handling | Regex redaction before LLM/verifier; raw source text retained for evidence | No Presidio/Llama Guard; retention policy not implemented |

These are regression checks, not proof of production accuracy.

---

## 7. Demo data plan

### Real public data
- One EU CSDDD document from EUR-Lex.
- One Federal Register document.
- One GDELT article about a supplier risk (real or realistic).
- One UFLPA/OpenSanctions entry (public).
- One Bangladesh labour/environment notice (public).

### Synthetic data
- Meghna Apparel Ltd. company profile.
- 40 suppliers and 60 factories.
- 12 policies, 6 contracts, 3 audit reports.
- Prior risks and actions.

### Labeling
- UI badge: "Demo data — synthetic" on synthetic records.
- README: "Synthetic company data is used for demonstration. Real public sources are cited."
- Demo voiceover: "This is a fictional company; the regulatory sources are real."

---

## 8. Risks and mitigations

| Risk | Mitigation |
|---|---|
| API rate limits | Cache, backoff, curated snapshots |
| Source HTML changes | Parser tests, fallback snapshots |
| Licensing/ToS | Use public APIs, respect robots, store only needed text |
| Data freshness | Show last sync; stale source warning |
| Hallucinated citations | Verifier agent; quote must exist in source |
| PII leakage | Presidio redaction; local models |
| Defamation | No real accusations; synthetic company; "risk signal" language |
| Broken links | Store hash and quote; link checker |

---

## 9. Open questions

- Which live source is most reliable from Bangladesh? (Federal Register, EUR-Lex, GDELT?)
- Do we have an OpenSanctions API key?
- Should the Bangladesh snapshot be scraped or manually curated?
- Do we need Bengali language support in the MVP?
- Which source should be the "second stream" in the demo: GDELT or UFLPA?
