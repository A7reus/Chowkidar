"""Project the supply-chain knowledge graph from Postgres into Neo4j.

Idempotent: re-running MERGEs the same nodes and relationships and removes the
workspace's stale ones. Needs NEO4J_URI, NEO4J_USER and NEO4J_PASSWORD.

Usage:
    cd apps/api && uv run python -m scripts.graph_sync
"""

from __future__ import annotations

import asyncio
import json
import sys

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal, engine
from app.graph.neo4j_client import close_store, get_store, sanitize_error
from app.graph.neo4j_sync import sync_graph


async def main() -> int:
    if not get_settings().neo4j_configured:
        print("NEO4J_URI is not set; nothing to sync.", file=sys.stderr)
        return 2
    store = get_store()
    try:
        async with AsyncSessionLocal() as session:
            result = await sync_graph(session, store)
    except Exception as exc:
        print(f"graph sync failed: {sanitize_error(exc)}", file=sys.stderr)
        return 1
    finally:
        await close_store()
        await engine.dispose()
    print(json.dumps(result.as_dict(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
