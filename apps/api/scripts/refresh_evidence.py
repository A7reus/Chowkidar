"""Backfill LLM chunk contexts and/or re-embed stored evidence in place.

Usage:
    cd apps/api && uv run python -m scripts.refresh_evidence            # add missing contexts
    cd apps/api && uv run python -m scripts.refresh_evidence --reembed  # also re-embed all chunks

Context generation needs RAG_CONTEXTUAL_MODE=llm and a live LLM (LLM_MODE=live|hybrid
with a provider key). Re-embedding uses the configured EMBEDDING_MODE.
"""

from __future__ import annotations

import argparse
import asyncio

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.rag.backfill import refresh_evidence


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reembed", action="store_true", help="re-embed every chunk")
    parser.add_argument(
        "--no-context", action="store_true", help="skip context generation (re-embed only)"
    )
    parser.add_argument("--attempts", type=int, default=3)
    args = parser.parse_args()
    settings = get_settings()
    print(
        f"embedding_mode={settings.embedding_mode} rag_contextual_mode={settings.rag_contextual_mode} "
        f"llm_mode={settings.llm_mode}"
    )
    async with AsyncSessionLocal() as session:
        counts = await refresh_evidence(
            session,
            contextualize=not args.no_context,
            reembed=args.reembed,
            max_attempts=args.attempts,
        )
    print(counts)


if __name__ == "__main__":
    asyncio.run(main())
