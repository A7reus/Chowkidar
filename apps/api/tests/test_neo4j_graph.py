"""Neo4j graph backend: projection, Cypher traversal, fallback and parity.

Unit tests use fake stores. ``BruteForceStore`` answers the traversal query by
enumerating every path the Cypher pattern matches (relationship-unique trails
of 1..N hops, no company in the middle, shortest first, then smallest list of
relationship ``ord`` values), so it checks the tie-break argument in
``app.graph.neo4j_traversal`` independently of the breadth-first walk.

The integration test at the bottom runs against a real Neo4j and is skipped
unless ``NEO4J_URI`` is set in the environment.
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

import pytest
from app.core.config import Settings, get_settings
from app.graph import backend as graph_backend
from app.graph import neo4j_sync
from app.graph.neo4j_client import BackendStatus, Neo4jStore, sanitize_error, status
from app.graph.neo4j_sync import (
    DELETE_STALE_NODES,
    DELETE_STALE_RELATIONSHIPS,
    PUBLISHED,
    RECORD_SYNC,
    SCHEMA_STATEMENTS,
    TRAVERSAL_REL_TYPES,
    Projection,
    build_projection,
    entity_key,
    write_projection,
)
from app.graph.neo4j_traversal import (
    FOUND_SEEDS_QUERY,
    build_traversal_query,
    neo4j_walks,
    walk_signature,
)
from app.graph.parity import compare_walks
from app.rag import graph_rag
from app.rag.graph_rag import GraphRows, KnowledgeGraph, WalkOutcome, traverse
from app.schemas import GraphRAGResponse
from app.services.graph import build_supply_graph
from app.services.search import graph_rag_response
from neo4j.exceptions import ServiceUnavailable
from tests.test_graph_rag import World, _hit, _world


@pytest.fixture(autouse=True)
def _reset_status():
    status.reset()
    yield
    status.reset()


def _rows(world: World) -> GraphRows:
    evidence = [
        (world.risks["sanctions"].id, world.chunks["entity_match"].id, world.signals["entity_match"].id),
        (world.risks["traceability"].id, world.chunks["uflpa"].id, world.signals["uflpa"].id),
    ]
    source_id = world.signals["uflpa"].source_id
    source = SimpleNamespace(
        id=source_id,
        name="DHS — UFLPA Entity List",
        stream_key="dhs_uflpa",
        source_type="sanctions",
        jurisdiction="US",
        connector_key="fixture",
        url="https://example.gov",
    )
    return GraphRows(
        company=world.company,
        suppliers=list(world.suppliers.values()),
        buyers=list(world.buyers.values()),
        policies=list(world.policies.values()),
        signals=list(world.signals.values()),
        obligations=list(world.obligations.values()),
        risks=list(world.risks.values()),
        risk_evidence=evidence,
        signal_chunks=[(chunk.id, chunk.signal_id) for chunk in world.chunks.values()],
        source_names={source_id: source.name},
        sources=[source],
    )


class BruteForceStore:
    """Answers the Graph RAG Cypher queries from a ``Projection`` in Python."""

    def __init__(self, projection: Projection) -> None:
        self.projection = projection
        self.queries: list[tuple[str, dict]] = []
        self.kinds: dict[str, str] = {}
        for label, rows in projection.nodes.items():
            for row in rows:
                self.kinds[row["key"]] = label
        self.adjacency: dict[str, list[tuple[str, dict]]] = {}
        for rel_type, rows in projection.relationships.items():
            if rel_type not in TRAVERSAL_REL_TYPES:
                continue
            for row in rows:
                self.adjacency.setdefault(row["source_key"], []).append((row["target_key"], row))
                self.adjacency.setdefault(row["target_key"], []).append((row["source_key"], row))

    def _id(self, key: str) -> str:
        return key.split("|", 1)[1]

    async def read(self, query: str, params: Mapping[str, Any] | None = None) -> list[dict]:
        params = dict(params or {})
        self.queries.append((query, params))
        if query == FOUND_SEEDS_QUERY:
            return [{"found": [self._id(k) for k in params["keys"] if k in self.kinds]}]
        match = re.search(r"\*1\.\.(\d)\]", query)
        assert match, query
        hops = int(match.group(1))
        rows: list[dict] = []
        for start in params["starts"]:
            best: dict[str, tuple[int, list[int], list[str], list[dict]]] = {}
            stack: list[tuple[str, list[str], list[dict]]] = [(start, [start], [])]
            while stack:
                node, path, rels = stack.pop()
                if (
                    rels
                    and node != start
                    and all(self.kinds[step] != "Company" for step in path[1:-1])
                ):
                    candidate = (len(rels), [r["props"]["ord"] for r in rels], path, rels)
                    current = best.get(node)
                    if current is None or candidate[:2] < current[:2]:
                        best[node] = candidate
                if len(rels) == hops:
                    continue
                for neighbor, rel in self.adjacency.get(node, []):
                    if any(rel is used for used in rels):
                        continue  # Cypher: relationships are unique within a path
                    stack.append((neighbor, [*path, neighbor], [*rels, rel]))
            for node, (length, _ords, path, rels) in best.items():
                rows.append(
                    {
                        "start": self._id(start),
                        "node": self._id(node),
                        "hop": length,
                        "path": [self._id(step) for step in path],
                        "edges": [
                            {
                                "source": rel["props"]["source_id"],
                                "target": rel["props"]["target_id"],
                                "label": rel["props"]["label"],
                                "inferred": rel["props"]["inferred"],
                            }
                            for rel in rels
                        ],
                    }
                )
        return rows


class RecordingWriter:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def write(self, query: str, params: Mapping[str, Any] | None = None) -> list[dict]:
        params = dict(params or {})
        self.calls.append((query, params))
        if "rows" in params:
            return [{"written": len(params["rows"])}]
        if "DELETE" in query:
            return [{"deleted": 0}]
        return []


class FailingStore:
    def __init__(self, exc: Exception) -> None:
        self.exc = exc
        self.calls = 0

    async def read(self, query: str, params: Mapping[str, Any] | None = None) -> list[dict]:
        self.calls += 1
        raise self.exc


# --------------------------------------------------------------------------- #
# Query building
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("hops", [1, 2, 3])
def test_traversal_query_inlines_a_validated_hop_bound(hops: int) -> None:
    query = build_traversal_query(hops)
    assert f"*1..{hops}]" in query
    assert "none(x IN nodes(p)[1..-1] WHERE x:Company)" in query
    assert "ORDER BY length(p), [r IN relationships(p) | r.ord]" in query
    assert PUBLISHED not in query  # lineage edges are not traversed
    for rel_type in TRAVERSAL_REL_TYPES:
        assert rel_type in query


@pytest.mark.parametrize("hops", [0, 4, -1, True, "2", 2.0])
def test_traversal_query_rejects_out_of_range_hops(hops: Any) -> None:
    with pytest.raises(ValueError):
        build_traversal_query(hops)


def test_merge_queries_only_accept_known_labels_and_types() -> None:
    assert "MERGE (n:ChowkidarEntity {key: row.key})" in neo4j_sync.merge_nodes_query("Supplier")
    assert "MERGE (a)-[r:AFFECTS]->(b)" in neo4j_sync.merge_relationships_query("AFFECTS")
    with pytest.raises(ValueError):
        neo4j_sync.merge_nodes_query("Supplier) DETACH DELETE (n")
    with pytest.raises(ValueError):
        neo4j_sync.merge_relationships_query("KNOWS")


# --------------------------------------------------------------------------- #
# Projection
# --------------------------------------------------------------------------- #


def test_projection_mirrors_the_graph_rag_graph() -> None:
    world = _world()
    projection = build_projection(_rows(world), world.graph)
    workspace = str(world.company.id)
    assert projection.workspace == workspace

    labels = {label: len(rows) for label, rows in projection.nodes.items()}
    assert labels == {
        "Company": 1,
        "Supplier": 4,
        "Buyer": 1,
        "Policy": 3,
        "Signal": 3,
        "Obligation": 2,
        "Risk": 2,
        "Source": 1,
    }
    traversal_rels = {
        t: rows for t, rows in projection.relationships.items() if t in TRAVERSAL_REL_TYPES
    }
    assert sum(len(rows) for rows in traversal_rels.values()) == len(world.graph.edges)
    assert len(projection.relationships[PUBLISHED]) == 3

    ords = sorted(row["props"]["ord"] for rows in traversal_rels.values() for row in rows)
    assert ords == list(range(len(world.graph.edges)))

    sunrise = next(
        row for row in projection.nodes["Supplier"] if row["props"]["name"].startswith("Sunrise")
    )
    assert sunrise["key"] == entity_key(workspace, world.nid("supplier", "sunrise"))
    assert sunrise["props"]["tier"] == 3
    assert sunrise["props"]["workspace"] == workspace
    assert traversal_rels["SUPPLIES"][0]["props"]["source_id"] == world.nid("supplier", "sunrise")
    inferred = traversal_rels["ADDRESSED_BY"]
    assert inferred and all(row["props"]["inferred"] for row in inferred)


@pytest.mark.asyncio
async def test_write_projection_creates_schema_batches_and_removes_stale() -> None:
    world = _world()
    projection = build_projection(_rows(world), world.graph)
    writer = RecordingWriter()
    result = await write_projection(writer, projection, run_id="run-1", batch_size=2)

    statements = [query for query, _params in writer.calls]
    assert statements[: len(SCHEMA_STATEMENTS)] == list(SCHEMA_STATEMENTS)
    assert all("IF NOT EXISTS" in statement for statement in SCHEMA_STATEMENTS)
    batches = [params for query, params in writer.calls if query.startswith("UNWIND")]
    assert batches and all(len(params["rows"]) <= 2 for params in batches)
    assert all(params["run"] == "run-1" for params in batches)
    assert all("MERGE" in query for query, _ in writer.calls if query.startswith("UNWIND"))

    tail = writer.calls[-3:]
    assert tail[0] == (DELETE_STALE_RELATIONSHIPS, {"workspace": projection.workspace, "run": "run-1"})
    assert tail[1] == (DELETE_STALE_NODES, {"workspace": projection.workspace, "run": "run-1"})
    assert tail[2][0] == RECORD_SYNC
    assert result.node_count == projection.node_count
    assert result.relationship_count == projection.relationship_count
    assert result.nodes["Supplier"] == 4


# --------------------------------------------------------------------------- #
# Traversal contract
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
@pytest.mark.parametrize("hops", [1, 2, 3])
async def test_cypher_semantics_match_breadth_first_walk_for_every_seed(hops: int) -> None:
    world = _world()
    projection = build_projection(_rows(world), world.graph)
    store = BruteForceStore(projection)
    seeds = list(world.graph.nodes)
    walks = await neo4j_walks(store, world.graph, projection.workspace, seeds, hops)
    for seed in seeds:
        local = traverse(world.graph, seed, hops=hops)
        assert compare_walks(local, walks[seed]) == [], seed
        for reach in walks[seed].values():
            if reach.via is not None:
                assert reach.via.id in world.graph.edges


@pytest.mark.asyncio
async def test_neo4j_walks_raise_when_projection_is_stale() -> None:
    world = _world()
    projection = build_projection(_rows(world), world.graph)
    projection.nodes["Supplier"] = [
        row for row in projection.nodes["Supplier"] if "SinoFab" not in row["props"]["name"]
    ]
    store = BruteForceStore(projection)
    outcome = await graph_backend.neo4j_walk_provider(
        world.graph, [world.nid("supplier", "sinofab")], 2, store=store
    )
    assert outcome == WalkOutcome(walks=None, backend="postgres", note="projection_stale")


@pytest.mark.asyncio
async def test_neo4j_result_has_the_same_shape_and_content_as_postgres() -> None:
    world = _world()
    projection = build_projection(_rows(world), world.graph)
    store = BruteForceStore(projection)

    async def retriever(session: Any, query: str, *, limit: int) -> list:
        return [_hit(world.chunks["entity_match"], 0.7), _hit(world.chunks["uflpa"], 0.5)]

    async def load(session: Any, *, extra_signal_ids: Any = ()) -> KnowledgeGraph:
        return world.graph

    async def no_chunks(*_args: Any, **_kwargs: Any) -> list:
        return []

    async def neo4j(graph: KnowledgeGraph, seeds: list[str], hops: int) -> WalkOutcome:
        return await graph_backend.neo4j_walk_provider(graph, seeds, hops, store=store)

    mp = pytest.MonkeyPatch()
    mp.setattr(graph_rag, "load_knowledge_graph", load)
    mp.setattr(graph_rag, "_load_graph_chunks", no_chunks)
    mp.setattr(get_settings(), "graph_backend", "postgres")
    try:
        pg = await graph_rag.graph_augmented_search(
            None, "SinoFab ownership", hops=3, retriever=retriever  # type: ignore[arg-type]
        )
        neo = await graph_rag.graph_augmented_search(
            None,  # type: ignore[arg-type]
            "SinoFab ownership",
            hops=3,
            retriever=retriever,
            walk_provider=neo4j,
        )
    finally:
        mp.undo()

    assert pg.graph_backend == "postgres" and neo.graph_backend == "neo4j"
    assert store.queries, "the Neo4j path must actually query the store"
    pg_payload = graph_rag_response(pg).model_dump(mode="json")
    neo_payload = graph_rag_response(neo).model_dump(mode="json")
    assert set(pg_payload) == set(neo_payload) == set(GraphRAGResponse.model_fields)
    for payload in (pg_payload, neo_payload):
        payload.pop("graph_backend")
    assert pg_payload == neo_payload
    assert status.last_used == "neo4j"


# --------------------------------------------------------------------------- #
# Fallback
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_unreachable_neo4j_falls_back_and_cools_down(monkeypatch) -> None:
    world = _world()
    store = FailingStore(ServiceUnavailable("Couldn't connect to bolt://neo4j:secret@db:7687"))
    seeds = [world.nid("supplier", "sinofab")]
    outcome = await graph_backend.neo4j_walk_provider(world.graph, seeds, 2, store=store)
    assert outcome.walks is None
    assert (outcome.backend, outcome.note) == ("postgres", "neo4j_unreachable")
    assert status.in_cooldown()
    assert status.last_error is not None and "secret" not in status.last_error

    # While cooling down, the configured store is not called at all.
    monkeypatch.setattr(get_settings(), "neo4j_uri", "bolt://localhost:7687")
    called = {"n": 0}

    def fake_get_store() -> Any:
        called["n"] += 1
        return store

    monkeypatch.setattr(graph_backend, "get_store", fake_get_store)
    outcome = await graph_backend.neo4j_walk_provider(world.graph, seeds, 2)
    assert outcome.note == "neo4j_unreachable"
    assert called["n"] == 0 and store.calls == 1


@pytest.mark.asyncio
async def test_query_errors_fall_back_without_cooldown() -> None:
    world = _world()
    store = FailingStore(RuntimeError("syntax"))
    outcome = await graph_backend.neo4j_walk_provider(
        world.graph, [world.nid("supplier", "sinofab")], 2, store=store
    )
    assert (outcome.backend, outcome.note) == ("postgres", "neo4j_error")
    assert not status.in_cooldown()


@pytest.mark.asyncio
async def test_unconfigured_neo4j_reports_postgres(monkeypatch) -> None:
    world = _world()
    monkeypatch.setattr(get_settings(), "neo4j_uri", "")
    outcome = await graph_backend.neo4j_walk_provider(world.graph, [], 2)
    assert (outcome.backend, outcome.note) == ("postgres", "neo4j_not_configured")
    assert status.last_used == "postgres"


def _settings(**values: Any) -> Settings:
    return Settings(_env_file=None, **values)  # pyright: ignore[reportCallIssue]


def test_graph_backend_setting_is_validated() -> None:
    assert _settings(graph_backend="neo4j", neo4j_uri="bolt://x:7687").neo4j_enabled
    assert not _settings(graph_backend="postgres", neo4j_uri="bolt://x:7687").neo4j_enabled
    assert not _settings(graph_backend="neo4j", neo4j_uri="").neo4j_enabled
    with pytest.raises(ValueError):
        _settings(graph_backend="memgraph")


def test_default_backend_is_postgres_and_skips_neo4j(monkeypatch) -> None:
    assert Settings.model_fields["graph_backend"].default == "postgres"
    monkeypatch.setattr(get_settings(), "graph_backend", "postgres")
    assert graph_rag._configured_walk_provider() is None
    monkeypatch.setattr(get_settings(), "graph_backend", "neo4j")
    assert graph_rag._configured_walk_provider() is graph_backend.neo4j_walk_provider


def test_sanitize_error_strips_uri_credentials() -> None:
    message = sanitize_error(OSError("failed bolt://neo4j:hunter2@host:7687\nstack"))
    assert message == "OSError: failed bolt://***@host:7687"


def test_backend_status_records_last_used() -> None:
    state = BackendStatus()
    state.record("postgres", "neo4j_unreachable")
    assert (state.last_used, state.note) == ("postgres", "neo4j_unreachable")
    assert state.last_used_at


@pytest.mark.asyncio
async def test_store_wraps_execute_query() -> None:
    class Record:
        def __init__(self, data: dict) -> None:
            self._data = data

        def data(self) -> dict:
            return self._data

    class Driver:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict]] = []

        async def execute_query(self, query: str, **kwargs: Any) -> Any:
            self.calls.append((query, kwargs))
            return type("Result", (), {"records": [Record({"x": 1})]})()

        async def close(self) -> None:
            return None

    driver = Driver()
    store = Neo4jStore(driver, database="neo4j")
    assert await store.read("RETURN 1 AS x", {"a": 1}) == [{"x": 1}]
    query, kwargs = driver.calls[0]
    assert kwargs["parameters_"] == {"a": 1} and kwargs["database_"] == "neo4j"


@pytest.mark.asyncio
async def test_background_refresh_is_a_noop_unless_neo4j_is_enabled(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "graph_backend", "postgres")

    async def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("should not sync")

    monkeypatch.setattr(neo4j_sync, "sync_graph", boom)
    await neo4j_sync.refresh_projection_in_background()


def test_supply_graph_builder_is_backend_neutral() -> None:
    data = {
        "company": [{"id": "company:1", "name": "Padma", "country": "BD", "sector": "RMG"}],
        "suppliers": [{"id": "supplier:1", "name": "Dhaka Knit", "tier": 1, "country": "BD"}],
        "policies": [{"id": "policy:1", "name": "Code", "version": "1.0", "owner": "Compliance"}],
        "risks": [
            {
                "id": "risk:1",
                "title": "Risk",
                "priority": "high",
                "score": 8,
                "status": "open",
                "supplier": "supplier:1",
                "obligation": "obligation:1",
                "obligation_title": "Obligation",
                "obligation_jurisdiction": "US",
                "obligation_type": "trade",
            }
        ],
    }
    nodes, edges = build_supply_graph(data)
    assert [node.kind for node in nodes] == [
        "company",
        "supplier",
        "policy",
        "risk",
        "obligation",
    ]
    assert {edge.label for edge in edges} == {
        "sources from",
        "governed by",
        "affects",
        "arises from",
    }


# --------------------------------------------------------------------------- #
# Integration: real Neo4j
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
@pytest.mark.skipif(not os.environ.get("NEO4J_URI"), reason="NEO4J_URI is not set")
async def test_real_neo4j_projection_traversal_and_stale_cleanup() -> None:
    from neo4j import AsyncGraphDatabase

    driver = AsyncGraphDatabase.driver(
        os.environ["NEO4J_URI"],
        auth=(os.environ.get("NEO4J_USER", "neo4j"), os.environ.get("NEO4J_PASSWORD", "")),
        notifications_min_severity="OFF",
    )
    store = Neo4jStore(driver, database=os.environ.get("NEO4J_DATABASE") or None)
    world = _world()
    world.company.id = uuid.uuid4()  # a throwaway workspace
    world.graph = world.build()
    rows = _rows(world)
    projection = build_projection(rows, world.graph)
    try:
        first = await write_projection(store, projection)
        again = await write_projection(store, projection)
        assert again.node_count == first.node_count == projection.node_count
        assert again.deleted_nodes == 0 and again.deleted_relationships == 0

        for hops in (1, 2, 3):
            seeds = list(world.graph.nodes)
            walks = await neo4j_walks(store, world.graph, projection.workspace, seeds, hops)
            for seed in seeds:
                local = walk_signature(traverse(world.graph, seed, hops=hops))
                assert walk_signature(walks[seed]) == local, (hops, seed)

        # Drop a supplier from Postgres: the next sync removes it from Neo4j.
        rows.suppliers = [s for s in rows.suppliers if not s.name.startswith("SinoFab")]
        pruned = await write_projection(store, build_projection(rows))
        assert pruned.deleted_nodes == 1
        found = await store.read(
            FOUND_SEEDS_QUERY,
            {"keys": [entity_key(projection.workspace, world.nid("supplier", "sinofab"))]},
        )
        assert found[0]["found"] == []
    finally:
        await store.write(
            "MATCH (n) WHERE n.workspace = $workspace DETACH DELETE n",
            {"workspace": projection.workspace},
        )
        await store.close()
