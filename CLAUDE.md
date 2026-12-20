# Chowkidar — guide for AI coding agents

Compliance risk intelligence for export supply chains (not legal advice).
FastAPI API in `apps/api` (uv), Next.js web app in `apps/web` (pnpm, next-intl
en/bn), shared docs in `docs/`. Read `README.md` for the product, `docs/ARCHITECTURE.md`
for the system, and `apps/web/AGENTS.md` before touching Next.js code (this
Next.js version differs from older training data).

## Honesty rules (non-negotiable)

- Never claim a capability that the code does not implement and a test or a
  recorded run does not verify. `docs/GAP_ANALYSIS.md` holds the rules and the
  status table; `docs/LIMITATIONS.md` holds the public boundaries.
- Pilot data is synthetic. Never invent traction, users, team members or numbers.
- Keep wording like "potential obligation" and "requires review"; the product
  must not issue legal conclusions.

## Commands

```bash
make setup            # install API (uv) and web (pnpm) dependencies
make services-up      # local Postgres (pgvector) and Neo4j via Docker
make migrate seed     # schema + deterministic demo data
make api / make web   # dev servers on :8000 / :3000
make check            # lint + types + tests for both apps (CI runs the same)
make evals            # 13 golden cases, 5 gates
make preflight ARGS="--expect-risks 8"   # read-only checks against the hosted pilot
```

API only: `cd apps/api && uv run ruff check app tests && uv run pyright && uv run pytest`.
Use `uv sync --extra dev`; `--all-extras` pulls heavy ML wheels and is slow.
Web only: `cd apps/web && pnpm lint && pnpm typecheck && pnpm test && pnpm build`.
After changing API response shapes, regenerate web types with `make api-types`.

## Conventions

- Tests must not import the real `litellm`: importing it runs `load_dotenv()` and
  leaks the repo `.env` into later tests. Stub it with
  `monkeypatch.setitem(sys.modules, "litellm", ...)` (see `tests/test_llamacpp_runtime.py`).
- Build `Settings(_env_file=None, ...)` in tests.
- Every UI string goes through `useTranslations` with keys in both
  `apps/web/messages/en.json` and `bn.json` (real Bengali, not copies).
- Audit every material mutation with `record_audit(..., payload=...)`; the audit
  log is hash-chained.
- Material actions need a human approver; MCP servers stay read-only.
- New settings: `app/core/config.py`, `.env.example` and `docs/ENVIRONMENT.md` together.
- Conventional commits (`docs/COMMIT_CONVENTIONS.md`); one PR per change; CI must pass.

## Hosted pilot (Render API, Netlify/Vercel web, Supabase)

- Pushing to `main` auto-deploys the API on Render; `infra/render.yaml` is the blueprint.
- Never run the seed against `PRODUCTION_DATABASE_URL`: it truncates `users` and
  breaks Supabase logins. Use `apps/api/scripts/reset_hosted.py` (dry run by
  default) after taking a `pg_dump` into `docs/private/backups/`.
- To add a source that was added to the fixture after the hosted seed, use
  `apps/api/scripts/ensure_sources.py`: it only inserts missing sources (audited),
  dry run by default.
- Render's edge rate-limits bursts from one IP (HTTP 429 "Just a moment…");
  pace scripted requests.
- The Gemini free tier allows about 20 requests per model per day; use local
  Ollama or llama.cpp (`LLM_LOCAL_ONLY=true`) for bulk jobs.
- `docs/private/` and `.env` hold credentials; they are gitignored. Never print
  or commit secrets.

## MCP

`.mcp.json` registers the team's read-only servers (`chowkidar-risk`,
`chowkidar-evidence`, `chowkidar-warehouse`) and the official Fetch server for MCP hosts such as
Claude Code. See `docs/MCP.md`.
