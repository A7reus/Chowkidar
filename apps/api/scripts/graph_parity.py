"""Parity check: Postgres vs Neo4j Graph RAG traversal on the demo queries.

Syncs the projection first, then for each Search-page suggestion and each hop
bound (1-3) compares the per-seed walks (reached nodes, hop, parent), the
subgraph and the readable traversal paths. Exits non-zero on any difference.

Usage:
    cd apps/api && uv run python -m scripts.graph_parity [--no-sync] [--json]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal, engine
from app.graph.backend import graph_workspace
from app.graph.neo4j_client import close_store, get_store
from app.graph.neo4j_sync import sync_graph
from app.graph.parity import compare_query
from app.rag.graph_rag import load_knowledge_graph
from app.rag.retrieval import search_evidence

# The suggestions on the Search page (apps/web/src/app/(app)/search/page.tsx).
DEMO_QUERIES = (
    "export proceeds",
    "forced labour",
    "CSDDD due diligence",
    "port strike",
    "factory safety",
    "UFLPA entity list",
    "SinoFab ownership",
    "Dhaka Knit risks",
)


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-sync", action="store_true", help="use the existing projection")
    parser.add_argument("--json", action="store_true", help="print JSON results")
    args = parser.parse_args(argv)
    if not get_settings().neo4j_configured:
        print("NEO4J_URI is not set.", file=sys.stderr)
        return 2
    store = get_store()
    assert store is not None
    cases = []
    try:
        async with AsyncSessionLocal() as session:
            if not args.no_sync:
                sync = await sync_graph(session, store)
                print(
                    f"synced {sync.node_count} nodes, {sync.relationship_count} relationships "
                    f"(workspace {sync.workspace})"
                )
            for query in DEMO_QUERIES:
                hits = await search_evidence(session, query, limit=8)
                graph = await load_knowledge_graph(
                    session,
                    extra_signal_ids=[hit.chunk.signal_id for hit in hits if hit.chunk.signal_id],
                )
                for hops in (1, 2, 3):
                    cases.append(
                        await compare_query(
                            store, graph, graph_workspace(graph), query, hits, hops=hops
                        )
                    )
    finally:
        await close_store()
        await engine.dispose()

    if args.json:
        print(json.dumps([case.as_dict() for case in cases], indent=2))
    else:
        print(f"{'query':<22} hops seeds reached  walks  nodes  paths")
        for case in cases:
            print(
                f"{case.query:<22} {case.hops:>4} {case.seeds:>5} {case.reached:>7}  "
                f"{'same' if not case.walk_mismatches else 'DIFF':>5}  "
                f"{'same' if case.nodes_equal else 'DIFF':>5}  "
                f"{'same' if case.paths_equal else 'DIFF':>5}"
            )
            for problem in case.walk_mismatches[:5]:
                print(f"    {problem}")
    failed = [case for case in cases if not case.ok]
    print(f"{len(cases) - len(failed)}/{len(cases)} query x hop cases identical")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
