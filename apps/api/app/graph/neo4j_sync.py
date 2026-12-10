"""Project the supply-chain knowledge graph from Postgres into Neo4j.

The projection is built from the same rows and the same ``build_knowledge_graph``
call that Graph RAG uses in memory, so Neo4j holds exactly the nodes and edges
the Postgres path walks (including the keyword-inferred obligation -> policy
edges, flagged ``inferred: true``). Source nodes and ``PUBLISHED`` edges are
added for lineage; Graph RAG traversal does not follow them.

Every node carries the ``:ChowkidarEntity`` label plus one kind label
(``:Company``, ``:Supplier``, ``:Buyer``, ``:Policy``, ``:Signal``,
``:Obligation``, ``:Risk``, ``:Source``), a ``workspace`` (the company id) and a
``key`` of ``<workspace>|<node id>``. Writes are idempotent ``MERGE`` statements
batched with ``UNWIND``; each run stamps a ``sync_run`` id and then deletes the
workspace's nodes and relationships that the run did not touch.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.rag.graph_rag import GraphRows, KnowledgeGraph, build_graph_from_rows, load_graph_rows

logger = logging.getLogger("chowkidar.graph.sync")

ENTITY_LABEL = "ChowkidarEntity"
SYNC_LABEL = "ChowkidarSync"
BATCH_SIZE = 500

# Graph RAG node kind -> Neo4j label.
NODE_LABELS: dict[str, str] = {
    "company": "Company",
    "supplier": "Supplier",
    "buyer": "Buyer",
    "policy": "Policy",
    "signal": "Signal",
    "obligation": "Obligation",
    "risk": "Risk",
    "source": "Source",
}
# Graph RAG edge label -> Neo4j relationship type. Direction is kept as stored.
REL_TYPES: dict[str, str] = {
    "sources from": "SOURCES_FROM",  # Company -> Supplier
    "supplies": "SUPPLIES",  # Supplier (tier n+1) -> Supplier (tier n)
    "produces for": "PRODUCES_FOR",  # Supplier -> Buyer
    "sells to": "SELLS_TO",  # Company -> Buyer
    "governed by": "GOVERNED_BY",  # Company -> Policy
    "mentions": "MENTIONS",  # Signal -> Supplier
    "creates obligation": "CREATES_OBLIGATION",  # Signal -> Obligation
    "affects": "AFFECTS",  # Risk -> Supplier
    "arises from": "ARISES_FROM",  # Risk -> Obligation
    "cites evidence from": "CITES_EVIDENCE_FROM",  # Risk -> Signal
    "named in": "NAMED_IN",  # Supplier/Buyer -> Policy
    "addressed by": "ADDRESSED_BY",  # Obligation -> Policy (inferred)
}
PUBLISHED = "PUBLISHED"  # Source -> Signal, lineage only
# Relationship types Graph RAG traversal follows (everything but PUBLISHED).
TRAVERSAL_REL_TYPES: tuple[str, ...] = tuple(REL_TYPES.values())

SCHEMA_STATEMENTS: tuple[str, ...] = (
    f"CREATE CONSTRAINT chowkidar_entity_key IF NOT EXISTS "
    f"FOR (n:{ENTITY_LABEL}) REQUIRE n.key IS UNIQUE",
    f"CREATE CONSTRAINT chowkidar_sync_workspace IF NOT EXISTS "
    f"FOR (n:{SYNC_LABEL}) REQUIRE n.workspace IS UNIQUE",
    f"CREATE INDEX chowkidar_entity_workspace IF NOT EXISTS FOR (n:{ENTITY_LABEL}) ON (n.workspace)",
    f"CREATE INDEX chowkidar_entity_workspace_id IF NOT EXISTS "
    f"FOR (n:{ENTITY_LABEL}) ON (n.workspace, n.id)",
)


class GraphWriter(Protocol):
    async def write(self, query: str, params: Mapping[str, Any] | None = None) -> list[dict]: ...


def workspace_id(company_id: Any | None) -> str:
    return str(company_id) if company_id else "default"


def entity_key(workspace: str, node_id: str) -> str:
    return f"{workspace}|{node_id}"


# --------------------------------------------------------------------------- #
# Projection (pure)
# --------------------------------------------------------------------------- #


@dataclass
class Projection:
    workspace: str
    # Neo4j label -> rows of {"key", "props"}.
    nodes: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    # Relationship type -> rows of {"source_key", "target_key", "props"}.
    relationships: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    @property
    def node_count(self) -> int:
        return sum(len(rows) for rows in self.nodes.values())

    @property
    def relationship_count(self) -> int:
        return sum(len(rows) for rows in self.relationships.values())


def _value(value: Any) -> Any:
    """Neo4j property values must be primitives or lists of primitives."""
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return str(value)


def _domain_props(kind: str, row: Any) -> dict[str, Any]:
    fields: dict[str, tuple[str, ...]] = {
        "company": ("name", "country", "sector"),
        "supplier": ("name", "tier", "country", "category", "risk_level", "status"),
        "buyer": ("name", "country"),
        "policy": ("name", "policy_type", "version", "owner", "status"),
        "signal": (
            "title",
            "signal_type",
            "severity",
            "jurisdiction",
            "status",
            "url",
            "published_at",
        ),
        "obligation": (
            "title",
            "jurisdiction",
            "obligation_type",
            "applies_to",
            "effective_date",
            "section_path",
            "status",
        ),
        "risk": (
            "title",
            "category",
            "score",
            "priority",
            "status",
            "severity",
            "verification_status",
        ),
        "source": ("name", "stream_key", "source_type", "jurisdiction", "connector_key", "url"),
    }
    return {name: _value(getattr(row, name, None)) for name in fields[kind]}


def _rows_by_node_id(rows: GraphRows) -> dict[str, tuple[str, Any]]:
    table: dict[str, tuple[str, Any]] = {}
    if rows.company is not None:
        table[f"company:{rows.company.id}"] = ("company", rows.company)
    groups: Iterable[tuple[str, Iterable[Any]]] = (
        ("supplier", rows.suppliers),
        ("buyer", rows.buyers),
        ("policy", rows.policies),
        ("signal", rows.signals),
        ("obligation", rows.obligations),
        ("risk", rows.risks),
    )
    for kind, items in groups:
        for item in items:
            table[f"{kind}:{item.id}"] = (kind, item)
    return table


def build_projection(rows: GraphRows, graph: KnowledgeGraph | None = None) -> Projection:
    """Nodes and typed relationships to write, from the Graph RAG graph."""
    graph = graph or build_graph_from_rows(rows)
    workspace = workspace_id(rows.company.id if rows.company is not None else None)
    projection = Projection(workspace=workspace)
    domain = _rows_by_node_id(rows)

    for node in graph.nodes.values():
        props: dict[str, Any] = {
            "id": node.id,
            "workspace": workspace,
            "kind": node.kind,
            "label": node.label,
            "detail": node.detail,
            "priority": node.priority,
            "jurisdiction": node.jurisdiction,
        }
        if node.id in domain:
            kind, row = domain[node.id]
            props.update({k: v for k, v in _domain_props(kind, row).items() if v is not None})
            props["label"] = node.label
        projection.nodes.setdefault(NODE_LABELS[node.kind], []).append(
            {"key": entity_key(workspace, node.id), "props": props}
        )

    signal_ids = {node.id for node in graph.nodes.values() if node.kind == "signal"}
    for source in rows.sources:
        source_node = f"source:{source.id}"
        props = {
            "id": source_node,
            "workspace": workspace,
            "kind": "source",
            "label": source.name,
            "detail": f"{source.source_type} · {source.jurisdiction}",
            **_domain_props("source", source),
        }
        projection.nodes.setdefault(NODE_LABELS["source"], []).append(
            {"key": entity_key(workspace, source_node), "props": props}
        )
    for signal in rows.signals:
        signal_node = f"signal:{signal.id}"
        if signal_node not in signal_ids:
            continue
        projection.relationships.setdefault(PUBLISHED, []).append(
            {
                "source_key": entity_key(workspace, f"source:{signal.source_id}"),
                "target_key": entity_key(workspace, signal_node),
                "props": {
                    "label": "published",
                    "inferred": False,
                    "source_id": f"source:{signal.source_id}",
                    "target_id": signal_node,
                    "ord": -1,
                    "workspace": workspace,
                },
            }
        )

    # ``ord`` is the edge's insertion order in the in-memory graph. Adjacency
    # lists are built in that order, so the Cypher traversal can break
    # shortest-path ties exactly as the breadth-first walk does.
    for ordinal, edge in enumerate(graph.edges.values()):
        rel_type = REL_TYPES[edge.label]
        projection.relationships.setdefault(rel_type, []).append(
            {
                "source_key": entity_key(workspace, edge.source),
                "target_key": entity_key(workspace, edge.target),
                "props": {
                    "label": edge.label,
                    "inferred": edge.inferred,
                    "source_id": edge.source,
                    "target_id": edge.target,
                    "ord": ordinal,
                    "workspace": workspace,
                },
            }
        )
    return projection


# --------------------------------------------------------------------------- #
# Cypher
# --------------------------------------------------------------------------- #


def merge_nodes_query(label: str) -> str:
    if label not in NODE_LABELS.values():
        raise ValueError(f"unknown node label: {label}")
    return (
        "UNWIND $rows AS row "
        f"MERGE (n:{ENTITY_LABEL} {{key: row.key}}) "
        f"SET n = row.props, n:{label}, n.key = row.key, n.sync_run = $run "
        "RETURN count(n) AS written"
    )


def merge_relationships_query(rel_type: str) -> str:
    if rel_type not in (*REL_TYPES.values(), PUBLISHED):
        raise ValueError(f"unknown relationship type: {rel_type}")
    return (
        "UNWIND $rows AS row "
        f"MATCH (a:{ENTITY_LABEL} {{key: row.source_key}}) "
        f"MATCH (b:{ENTITY_LABEL} {{key: row.target_key}}) "
        f"MERGE (a)-[r:{rel_type}]->(b) "
        "SET r = row.props, r.sync_run = $run "
        "RETURN count(r) AS written"
    )


DELETE_STALE_RELATIONSHIPS = (
    f"MATCH (:{ENTITY_LABEL} {{workspace: $workspace}})-[r]->(:{ENTITY_LABEL}) "
    "WHERE r.sync_run IS NULL OR r.sync_run <> $run "
    "DELETE r RETURN count(*) AS deleted"
)
DELETE_STALE_NODES = (
    f"MATCH (n:{ENTITY_LABEL} {{workspace: $workspace}}) "
    "WHERE n.sync_run IS NULL OR n.sync_run <> $run "
    "DETACH DELETE n RETURN count(*) AS deleted"
)
RECORD_SYNC = (
    f"MERGE (s:{SYNC_LABEL} {{workspace: $workspace}}) "
    "SET s.run = $run, s.synced_at = $synced_at, s.node_count = $node_count, "
    "s.relationship_count = $relationship_count "
    "RETURN s.run AS run"
)


def _batches(rows: list[dict[str, Any]], size: int) -> Iterable[list[dict[str, Any]]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


@dataclass
class SyncResult:
    workspace: str
    run_id: str
    nodes: dict[str, int]
    relationships: dict[str, int]
    deleted_nodes: int
    deleted_relationships: int
    synced_at: str
    duration_ms: int

    @property
    def node_count(self) -> int:
        return sum(self.nodes.values())

    @property
    def relationship_count(self) -> int:
        return sum(self.relationships.values())

    def as_dict(self) -> dict[str, Any]:
        return {
            "workspace": self.workspace,
            "run_id": self.run_id,
            "nodes": dict(self.nodes),
            "relationships": dict(self.relationships),
            "node_count": self.node_count,
            "relationship_count": self.relationship_count,
            "deleted_nodes": self.deleted_nodes,
            "deleted_relationships": self.deleted_relationships,
            "synced_at": self.synced_at,
            "duration_ms": self.duration_ms,
        }


async def ensure_schema(store: GraphWriter) -> None:
    """Create the uniqueness constraints and indexes (idempotent)."""
    for statement in SCHEMA_STATEMENTS:
        await store.write(statement)


async def write_projection(
    store: GraphWriter,
    projection: Projection,
    *,
    run_id: str | None = None,
    batch_size: int = BATCH_SIZE,
) -> SyncResult:
    started = time.monotonic()
    run_id = run_id or uuid.uuid4().hex
    await ensure_schema(store)

    node_counts: dict[str, int] = {}
    for label, rows in sorted(projection.nodes.items()):
        query = merge_nodes_query(label)
        for batch in _batches(rows, batch_size):
            result = await store.write(query, {"rows": batch, "run": run_id})
            node_counts[label] = node_counts.get(label, 0) + _first(result, "written", len(batch))

    rel_counts: dict[str, int] = {}
    for rel_type, rows in sorted(projection.relationships.items()):
        query = merge_relationships_query(rel_type)
        for batch in _batches(rows, batch_size):
            result = await store.write(query, {"rows": batch, "run": run_id})
            rel_counts[rel_type] = rel_counts.get(rel_type, 0) + _first(
                result, "written", len(batch)
            )

    params = {"workspace": projection.workspace, "run": run_id}
    deleted_rels = _first(await store.write(DELETE_STALE_RELATIONSHIPS, params), "deleted", 0)
    deleted_nodes = _first(await store.write(DELETE_STALE_NODES, params), "deleted", 0)
    synced_at = datetime.now(UTC).isoformat()
    await store.write(
        RECORD_SYNC,
        {
            **params,
            "synced_at": synced_at,
            "node_count": sum(node_counts.values()),
            "relationship_count": sum(rel_counts.values()),
        },
    )
    return SyncResult(
        workspace=projection.workspace,
        run_id=run_id,
        nodes=node_counts,
        relationships=rel_counts,
        deleted_nodes=deleted_nodes,
        deleted_relationships=deleted_rels,
        synced_at=synced_at,
        duration_ms=int((time.monotonic() - started) * 1000),
    )


def _first(result: list[dict], key: str, default: int) -> int:
    if not result:
        return default
    value = result[0].get(key)
    return int(value) if value is not None else default


async def sync_graph(session: AsyncSession, store: GraphWriter | None = None) -> SyncResult:
    """Load the relational graph and write it to Neo4j."""
    from app.graph.neo4j_client import get_store, status

    store = store or get_store()
    if store is None:
        raise RuntimeError("NEO4J_URI is not set; nothing to sync to")
    rows = await load_graph_rows(session)
    projection = build_projection(rows)
    try:
        result = await write_projection(store, projection)
    except Exception as exc:
        status.last_sync = {
            "ok": False,
            "error": status.record_failure(exc),
            "at": datetime.now(UTC).isoformat(),
        }
        raise
    status.last_sync = {"ok": True, **result.as_dict()}
    return result


async def refresh_projection_in_background() -> None:
    """Re-sync after a pipeline run; never raises (runs off the request path)."""
    settings = get_settings()
    if not (settings.neo4j_enabled and settings.graph_sync_after_pipeline):
        return
    from app.db.session import AsyncSessionLocal

    try:
        async with AsyncSessionLocal() as session:
            result = await sync_graph(session)
        logger.info(
            "neo4j projection refreshed: %s nodes, %s relationships, %s stale nodes removed",
            result.node_count,
            result.relationship_count,
            result.deleted_nodes,
        )
    except Exception as exc:
        from app.graph.neo4j_client import sanitize_error

        logger.warning("neo4j projection refresh failed: %s", sanitize_error(exc))
