# Chowkidar — Demo video package

**Status:** a captioned finals walkthrough is in the repository and can be
re-recorded with one script. It has **not** been uploaded to YouTube yet; do not
claim a YouTube URL until one exists.

| Item | Value |
|---|---|
| File | [`docs/assets/demo-walkthrough.mp4`](assets/demo-walkthrough.mp4) (6.6 MB) |
| Thumbnail | [`docs/assets/demo-walkthrough-thumbnail.png`](assets/demo-walkthrough-thumbnail.png) (1280×720) |
| Length | 2:41 |
| Resolution | 1280×720, H.264 MP4, no audio |
| Captions | Drawn in the page, one per scene |
| Recorded | 2026-12-12 against the local seeded demo (commit `aa13a2c`) |
| Runtime mode | Local `AUTH_MODE=dev`, `DEMO_MODE=true`, `LLM_MODE=mock`, `PIPELINE_NODE_DELAY_MS=700` |
| Hosted pilot shown | No; the hosted pilot is <https://ch0wkidar.netlify.app/> |
| Recorder | [`apps/web/scripts/record-demo.mjs`](../apps/web/scripts/record-demo.mjs) |
| MP4 SHA-256 | `af6f760d562a7fd198f68d9b01f25f0d579fdd9e9c1a7c41f2fccaae654d3da4` |
| Thumbnail SHA-256 | `62070287f6099fb7bf46c33ec830a701e58d2aa67113c0ee2083a27814ca3fe5` |

## What the recording shows

| Time | Scene | What is shown |
|---:|---|---|
| 0:00 | Title | Product line and the synthetic-data / not-legal-advice boundary |
| 0:06 | Login | Four seeded demo roles |
| 0:12 | Dashboard | Ranked open risks for the fictional exporter Padma Apparel |
| 0:18 | Live pipeline | A mock-model run; the agent strip updates node by node over Server-Sent Events |
| 0:28 | Analytics | D3 likelihood × severity heat-map, warehouse insights (anomaly tests, HHI), exposure treemap |
| 0:44 | Sources | Six streams with live/fixture/fallback labels |
| 0:52 | Upload | A text document becomes a signal with evidence chunks |
| 0:58 | Risk register | Deterministic score ordering |
| 1:04 | Risk detail | Potential UFLPA ownership match: verified quote, score breakdown, draft actions, lineage |
| 1:18 | Graph | Supply-chain graph and node inspector |
| 1:28 | Search | Graph RAG: cited chunks plus resolved entities and multi-hop paths |
| 1:42 | Approvals | Analyst is read-only; approver records a rationale-backed decision |
| 1:56 | Audit | Admin-only audit trail; the SHA-256 hash chain is verified |
| 2:08 | Evaluations | 13 golden cases, 5 gates |
| 2:14 | Bengali | The dashboard in Bengali |
| 2:20 | Public docs | `/docs` with live aggregate status from the API |
| 2:30 | Close | MCP servers, model routing, links, boundaries |

## Honest boundaries

- It is a **local deterministic demo**, not a recording of the hosted Supabase
  deployment. The top bar shows `MOCK` on purpose; no live Gemini, Groq,
  Ollama or llama.cpp call is shown.
- `PIPELINE_NODE_DELAY_MS=700` slows the mock pipeline so the streamed progress
  is visible. Real runs are not paced.
- The closing card names the MCP servers and local runtimes; the video does not
  demonstrate them. The MCP calls from Claude Code are documented in
  [`MCP.md`](MCP.md); llama.cpp has no recorded benchmark yet.
- The data is the synthetic Padma Apparel seed. The approval is a demo decision.
- The 13/13 evaluation result is synthetic and deterministic-only.

## YouTube upload metadata

**Title**

```text
Chowkidar — Compliance risk intelligence for export supply chains | 2:41 demo
```

**Description**

```text
Chowkidar watches regulatory, sanctions and news streams for a fictional Bangladeshi garment exporter, turns relevant signals into cited, deterministically scored risks with draft remediation, and requires a named human approver for every material decision. Every action is written to a hash-chained audit trail.

0:00 Intro
0:06 Roles and sign-in
0:12 Dashboard
0:18 Live agent pipeline (Server-Sent Events)
0:28 Heat-map, anomaly tests and exposure treemap
0:44 Sources and document upload
0:58 Risk register and a cited risk
1:18 Supply-chain graph
1:28 Graph RAG evidence search
1:42 Human approval
1:56 Hash-chained audit trail
2:08 Evaluation gates
2:14 Bengali interface
2:20 Public docs with live status

Live pilot: https://ch0wkidar.netlify.app/
Docs: https://ch0wkidar.netlify.app/docs
Repository: https://github.com/A7reus/Chowkidar

Recorded locally against the seeded demo with the deterministic mock model path. Pilot data is synthetic. Chowkidar is compliance risk intelligence, not legal advice.
```

**Tags**

```text
compliance, RegTech, supply chain, export compliance, AI agents, LangGraph, Graph RAG, MCP, risk management, UFLPA, CSDDD, Bangladesh RMG, FastAPI, Next.js
```

**Settings**

- Visibility: public (preferred for judges) or unlisted.
- Audience: not made for kids. Category: Science & Technology. Language: English.
- Thumbnail: `docs/assets/demo-walkthrough-thumbnail.png`.
- Captions are in the picture; no subtitle file is needed.

## After uploading

1. Put the YouTube URL in `docs/SUBMISSION.md` and the README.
2. Remove placeholder wording only after the URL resolves.
3. Keep the MP4 in the repository as a backup.

## Re-recording

```bash
make services-up migrate seed     # fresh deterministic data; the walkthrough records an approval
cd apps/api && PIPELINE_NODE_DELAY_MS=700 uv run uvicorn app.main:app --port 8000
cd apps/web && pnpm build && pnpm exec next start -p 3000
cd apps/web && node scripts/record-demo.mjs                 # writes docs/assets/demo-walkthrough.mp4
cd apps/web && node scripts/record-demo.mjs --shots /tmp/x  # one PNG per scene, no video
```

The script uses Playwright Chromium at 1280×720 and ffmpeg (H.264, CRF 22). The
web app must run on port 3000 because the API's CORS list allows it. Re-seed
before each take. No hosted data or credentials are used.
