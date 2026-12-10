"""Compare the Postgres (in-memory) and Neo4j (Cypher) Graph RAG traversals.

For every seed a query resolves, both backends walk 1..3 hops and the walks are
compared node by node: reached set, hop distance and chosen parent. The full
Graph RAG result (subgraph nodes and readable traversal paths) is compared too,
because that is what the API, MCP tool and UI show.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.graph.neo4j_traversal import GraphReader, neo4j_walks, walk_signature
from app.rag.graph_rag import (
    KnowledgeGraph,
    build_graph_context,
    fuse,
    resolve_seeds,
    traverse,
)
from app.rag.retrieval import SearchHit


@dataclass
class ParityCase:
    query: str
    hops: int
    seeds: int
    reached: int
    walk_mismatches: list[str] = field(default_factory=list)
    nodes_equal: bool = True
    paths_equal: bool = True
    paths: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.walk_mismatches and self.nodes_equal and self.paths_equal

    def as_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "hops": self.hops,
            "seeds": self.seeds,
            "reached": self.reached,
            "ok": self.ok,
            "walk_mismatches": self.walk_mismatches,
            "nodes_equal": self.nodes_equal,
            "paths_equal": self.paths_equal,
        }


def compare_walks(
    postgres: Mapping[str, Any], neo4j: Mapping[str, Any]
) -> list[str]:
    """Differences between two ``{node: Reach}`` walks, as readable strings."""
    left, right = walk_signature(postgres), walk_signature(neo4j)
    problems = [f"only postgres reached {node}" for node in sorted(left.keys() - right.keys())]
    problems += [f"only neo4j reached {node}" for node in sorted(right.keys() - left.keys())]
    for node in sorted(left.keys() & right.keys()):
        if left[node] != right[node]:
            problems.append(f"{node}: postgres {left[node]} vs neo4j {right[node]}")
    return problems


async def compare_query(
    store: GraphReader,
    graph: KnowledgeGraph,
    workspace: str,
    query: str,
    hits: Sequence[SearchHit],
    *,
    hops: int,
) -> ParityCase:
    _entities, seeds = resolve_seeds(graph, query, hits)
    seed_ids = list(dict.fromkeys(seed.node_id for seed in seeds))
    remote = await neo4j_walks(store, graph, workspace, seed_ids, hops)
    mismatches: list[str] = []
    reached: set[str] = set()
    for seed_id in seed_ids:
        local = traverse(graph, seed_id, hops=hops)
        reached.update(local)
        for problem in compare_walks(local, remote.get(seed_id, {})):
            mismatches.append(f"seed {seed_id}: {problem}")

    postgres_result = fuse(
        graph, query, hits, hops=hops, context=build_graph_context(graph, query, hits, hops=hops)
    )
    neo4j_result = fuse(
        graph,
        query,
        hits,
        hops=hops,
        context=build_graph_context(graph, query, hits, hops=hops, walks=remote),
    )
    pg_paths = [path.description for path in postgres_result.paths]
    neo_paths = [path.description for path in neo4j_result.paths]
    return ParityCase(
        query=query,
        hops=hops,
        seeds=len(seed_ids),
        reached=len(reached),
        walk_mismatches=mismatches,
        nodes_equal=[(n.id, n.hop) for n in postgres_result.nodes]
        == [(n.id, n.hop) for n in neo4j_result.nodes],
        paths_equal=pg_paths == neo_paths,
        paths=neo_paths,
    )
