"""Graph RAG multi-hop traversal as Cypher variable-length path queries.

``app.rag.graph_rag.traverse`` walks breadth-first from each seed, up to 1-3
hops, never expanding the company hub, and keeps the first-discovered parent of
every node. The query below computes the same thing in Neo4j:

* ``(s)-[:TYPES*1..N]-(n)`` enumerates undirected paths of length 1..N over the
  Graph RAG relationship types (``PUBLISHED`` lineage edges are excluded);
* ``none(x IN nodes(p)[1..-1] WHERE x:Company)`` forbids passing *through* the
  company node, which matches "reached but never expanded";
* for each reached node the shortest path wins, and ties are broken by the
  lexicographically smallest list of relationship ``ord`` values. ``ord`` is
  the edge's insertion order in the in-memory graph, and breadth-first
  discovery order is exactly that lexicographic order, so the chosen parent is
  the one the Python walk picks.

The result is converted back to the ``{node_id: Reach}`` walks the rest of the
pipeline consumes, so fusion, path descriptions and the API response shape
are unchanged.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from app.graph.neo4j_sync import ENTITY_LABEL, TRAVERSAL_REL_TYPES, entity_key
from app.rag.graph_rag import HOP_DECAY, KGEdge, KnowledgeGraph, Reach

MIN_HOPS = 1
MAX_HOPS = 3


class GraphReader(Protocol):
    async def read(self, query: str, params: Mapping[str, Any] | None = None) -> list[dict]: ...


class ProjectionStale(Exception):
    """The Neo4j projection does not match the relational graph."""


def build_traversal_query(hops: int) -> str:
    """Variable-length path query for 1..``hops`` hops.

    Cypher does not accept a parameter as a path-length bound, so the bound is
    validated as an integer in 1..3 and inlined.
    """
    if isinstance(hops, bool) or not isinstance(hops, int) or not MIN_HOPS <= hops <= MAX_HOPS:
        raise ValueError(f"hops must be an integer between {MIN_HOPS} and {MAX_HOPS}")
    rel_types = "|".join(TRAVERSAL_REL_TYPES)
    return (
        "UNWIND $starts AS start_key "
        f"MATCH (s:{ENTITY_LABEL} {{key: start_key}}) "
        f"MATCH p = (s)-[:{rel_types}*1..{hops}]-(n:{ENTITY_LABEL}) "
        "WHERE n <> s AND none(x IN nodes(p)[1..-1] WHERE x:Company) "
        "WITH s, n, p ORDER BY length(p), [r IN relationships(p) | r.ord] "
        "WITH s, n, collect(p)[0] AS best "
        "RETURN s.id AS start, n.id AS node, length(best) AS hop, "
        "[x IN nodes(best) | x.id] AS path, "
        "[r IN relationships(best) | "
        "{source: r.source_id, target: r.target_id, label: r.label, inferred: r.inferred}] "
        "AS edges"
    )


FOUND_SEEDS_QUERY = (
    f"MATCH (s:{ENTITY_LABEL}) WHERE s.key IN $keys RETURN collect(s.id) AS found"
)


async def neo4j_walks(
    store: GraphReader,
    graph: KnowledgeGraph,
    workspace: str,
    seed_ids: Sequence[str],
    hops: int,
) -> dict[str, dict[str, Reach]]:
    """Per-seed walks computed in Neo4j, in the shape ``traverse`` returns.

    Raises ``ProjectionStale`` when a seed that has edges in the relational
    graph is missing from Neo4j, or Neo4j returns a node the relational graph
    no longer has: the caller then falls back to the in-memory walk.
    """
    query = build_traversal_query(hops)
    seeds = list(dict.fromkeys(seed for seed in seed_ids if seed in graph.nodes))
    keys = [entity_key(workspace, seed) for seed in seeds]
    found_rows = await store.read(FOUND_SEEDS_QUERY, {"keys": keys})
    found = set(found_rows[0].get("found") or []) if found_rows else set()
    missing = [seed for seed in seeds if seed not in found and graph.neighbors(seed)]
    if missing:
        raise ProjectionStale(f"{len(missing)} seed node(s) are not in the Neo4j projection")

    walks: dict[str, dict[str, Reach]] = {
        seed: {seed: Reach(hop=0, relevance=1.0, parent=None, via=None)} for seed in seeds
    }
    present = [entity_key(workspace, seed) for seed in seeds if seed in found]
    rows = await store.read(query, {"starts": present}) if present else []
    for row in rows:
        start, node, path = row["start"], row["node"], list(row["path"])
        if node not in graph.nodes or any(step not in graph.nodes for step in path):
            raise ProjectionStale("Neo4j returned a node that is not in the relational graph")
        if start not in walks:
            continue
        hop = int(row["hop"])
        edge = row["edges"][-1]
        walks[start][node] = Reach(
            hop=hop,
            relevance=HOP_DECAY**hop,
            parent=path[-2],
            via=KGEdge(
                source=edge["source"],
                target=edge["target"],
                label=edge["label"],
                inferred=bool(edge.get("inferred")),
            ),
        )
    return walks


def walk_signature(walk: Mapping[str, Reach]) -> dict[str, tuple[int, str | None]]:
    """``{node: (hop, parent)}``: what parity checks compare."""
    return {node: (reach.hop, reach.parent) for node, reach in walk.items()}
