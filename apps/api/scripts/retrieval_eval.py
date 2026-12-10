"""Paraphrase retrieval check: does search find the right source without shared keywords?

Each query paraphrases a seeded signal with few or no words in common, so it
separates semantic retrieval from keyword matching. Reports rank of the
expected document in the top 5 and the mean reciprocal rank (MRR).

Usage:
    cd apps/api && uv run python -m scripts.retrieval_eval
"""

from __future__ import annotations

import asyncio
import re

from app.db.session import AsyncSessionLocal, engine
from app.rag.retrieval import search_evidence

CASES: dict[str, str] = {
    "coerced workers in the cotton supply chain": r"UFLPA|forced",
    "money from overseas buyers must come back to the country": r"export-proceeds",
    "ships stuck because harbour staff walked out": r"port workers",
    "obligation for big companies to check human rights impacts of suppliers": r"CSDDD|due diligence",
    "blaze at a clothing plant": r"Fire reported",
}


async def main() -> None:
    reciprocal: list[float] = []
    mode = "-"
    async with AsyncSessionLocal() as session:
        for query, expected in CASES.items():
            hits = await search_evidence(session, query, limit=5)
            mode = hits[0].mode if hits else mode
            titles = [
                hit.chunk.content.split("\n", 1)[0].removeprefix("Document: ") for hit in hits
            ]
            rank = next(
                (
                    index + 1
                    for index, title in enumerate(titles)
                    if re.search(expected, title, re.I)
                ),
                None,
            )
            reciprocal.append(1.0 / rank if rank else 0.0)
            print(f"  rank {rank or '-':>2}  {query}")
    await engine.dispose()
    print(f"embedding backend: {mode}   MRR@5: {sum(reciprocal) / len(reciprocal):.3f}")


if __name__ == "__main__":
    asyncio.run(main())
