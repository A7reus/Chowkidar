"""Choose Neo4j or Postgres for each graph read, and fall back honestly.

With ``GRAPH_BACKEND=neo4j`` the Graph RAG walk and the ``/graph`` view read
the Neo4j projection. If Neo4j is not configured, unreachable, errors, or holds
a projection that no longer matches Postgres, the read is served from Postgres
and the response says so (``graph_backend="postgres"`` plus a note). A
connection failure puts Neo4j on a short cooldown so requests do not each wait
for the connect timeout.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from app.core.config import get_settings
from app.graph.neo4j_client import get_store, status
from app.graph.neo4j_sync import ENTITY_LABEL, SYNC_LABEL, workspace_id
from app.graph.neo4j_traversal import ProjectionStale, neo4j_walks
from app.rag.graph_rag import KnowledgeGraph, WalkOutcome


class GraphReader(Protocol):
    async def read(self, query: str, params: Mapping[str, Any] | None = None) -> list[dict]: ...


def graph_workspace(graph: KnowledgeGraph) -> str:
    company = next((node for node in graph.nodes.values() if node.kind == "company"), None)
    return workspace_id(company.id.split(":", 1)[1] if company else None)


def neo4j_skip_reason() -> str | None:
    settings = get_settings()
    if not settings.neo4j_configured:
        return "neo4j_not_configured"
    if status.in_cooldown():
        return "neo4j_unreachable"
    return None


async def neo4j_walk_provider(
    graph: KnowledgeGraph,
    seed_ids: list[str],
    hops: int,
    *,
    store: GraphReader | None = None,
) -> WalkOutcome:
    """Graph RAG walk provider for ``GRAPH_BACKEND=neo4j``."""
    reason = None if store is not None else neo4j_skip_reason()
    if reason is None:
        store = store or get_store()
        if store is None:
            reason = "neo4j_not_configured"
    if reason is not None or store is None:
        status.record("postgres", reason)
        return WalkOutcome(walks=None, backend="postgres", note=reason)
    try:
        walks = await neo4j_walks(store, graph, graph_workspace(graph), seed_ids, hops)
    except ProjectionStale as exc:
        status.last_error = str(exc)
        status.record("postgres", "projection_stale")
        return WalkOutcome(walks=None, backend="postgres", note="projection_stale")
    except Exception as exc:
        reason = status.record_failure(exc)
        status.record("postgres", reason)
        return WalkOutcome(walks=None, backend="postgres", note=reason)
    status.record("neo4j")
    return WalkOutcome(walks=walks, backend="neo4j")


# --------------------------------------------------------------------------- #
# /graph view
# --------------------------------------------------------------------------- #

SUPPLY_GRAPH_QUERIES: dict[str, str] = {
    "sync": f"MATCH (m:{SYNC_LABEL} {{workspace: $workspace}}) RETURN m.synced_at AS synced_at",
    "company": (
        f"MATCH (c:{ENTITY_LABEL}:Company {{workspace: $workspace}}) "
        "RETURN c.id AS id, c.name AS name, c.country AS country, c.sector AS sector LIMIT 1"
    ),
    "suppliers": (
        f"MATCH (s:{ENTITY_LABEL}:Supplier {{workspace: $workspace}}) "
        "RETURN s.id AS id, s.name AS name, s.tier AS tier, s.country AS country "
        "ORDER BY s.tier, s.name"
    ),
    "policies": (
        f"MATCH (p:{ENTITY_LABEL}:Policy {{workspace: $workspace}}) "
        "RETURN p.id AS id, p.name AS name, p.version AS version, p.owner AS owner "
        "ORDER BY p.name LIMIT 5"
    ),
    "risks": (
        f"MATCH (r:{ENTITY_LABEL}:Risk {{workspace: $workspace}}) "
        "WITH r ORDER BY r.score DESC LIMIT 8 "
        "OPTIONAL MATCH (r)-[:AFFECTS]->(s:Supplier) "
        "OPTIONAL MATCH (r)-[:ARISES_FROM]->(o:Obligation) "
        "RETURN r.id AS id, r.title AS title, r.priority AS priority, r.score AS score, "
        "r.status AS status, s.id AS supplier, o.id AS obligation, o.title AS obligation_title, "
        "o.jurisdiction AS obligation_jurisdiction, o.obligation_type AS obligation_type "
        "ORDER BY r.score DESC"
    ),
}


async def read_supply_graph(store: GraphReader, workspace: str) -> dict[str, list[dict]]:
    params = {"workspace": workspace}
    return {name: await store.read(query, params) for name, query in SUPPLY_GRAPH_QUERIES.items()}
