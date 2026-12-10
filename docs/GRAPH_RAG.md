# Graph RAG

`GET /api/v1/search/graph?q=...&hops=2` (or `GET /api/v1/search?q=...&graph_augmented=true`) runs the normal hybrid retrieval, then adds the knowledge graph around it ([`apps/api/app/rag/graph_rag.py`](../apps/api/app/rag/graph_rag.py)):

1. **Hybrid retrieval.** The same pgvector + full-text search, RRF and rerank as `/api/v1/search`.
2. **Entity resolution.** Suppliers, buyers, the company and policies are matched by name alias ("SinoFab", "Dhaka Knit"); obligations, risks and signals by IDF-weighted keyword overlap; jurisdictions from terms such as "UFLPA" or "Gazipur". Each retrieved chunk is also linked to the graph through its source signal and any risk that cites it.
3. **Multi-hop traversal.** A breadth-first walk of 1 to 3 hops over supplier → risk → obligation → signal → buyer → policy edges, including tier-chain (`parent_supplier_id`) links. The company node is a hub, so it is reached but never expanded. Relevance halves with each hop and the subgraph is capped at 40 nodes.
4. **Fusion.** Chunks are re-ranked with 25% of the score from how closely they connect to the entities named in the query. Each chunk lists its linked entities, evidence reachable only through the graph is returned separately as `graph_evidence`, and readable `paths` explain the traversal.

```bash
curl -s -H 'X-Demo-Role: analyst' \
  'http://localhost:8000/api/v1/search/graph?q=SinoFab+ownership&hops=2' | jq '.traversal_summary, .paths[].description'
```

The Search page has a **Graph RAG** switch (on by default) that shows linked entities on each chunk, a graph-context panel with traversal paths, and the graph-only evidence. The evidence MCP server exposes the same thing as `search_evidence_with_graph`.

## Optional Neo4j backend

By default (`GRAPH_BACKEND=postgres`) the graph is built from the relational tables and walked in memory. **The hosted pilot runs this way.** With `GRAPH_BACKEND=neo4j`, step 3 runs in Neo4j as a Cypher variable-length path query over a projection of the same graph. The `/graph` page reads the same projection. Entity resolution, fusion and the response shape do not change, so the API, the `search_evidence_with_graph` MCP tool and the UI work the same way on either backend.

### Run it locally

```bash
docker compose -f infra/docker-compose.yml up -d neo4j     # neo4j:5.26-community
export NEO4J_URI=bolt://localhost:7687 NEO4J_USER=neo4j NEO4J_PASSWORD=chowkidar-dev
make graph-sync      # project Postgres -> Neo4j (idempotent)
make graph-parity    # compare Postgres and Neo4j traversal on the demo queries
GRAPH_BACKEND=neo4j make api
```

`GET /api/v1/search/graph` returns `graph_backend` (`neo4j` or `postgres`) and `graph_backend_note`. `GET /api/v1/graph` returns `backend`, `backend_note` and `projection_synced_at`. `GET /api/v1/meta` returns the configured `graph_backend`, the backend that served the most recent graph read (`graph_backend_last_used`), the last error and the last sync result. The Search page and the `/graph` page show which backend served them.

### Projection (`apps/api/app/graph/neo4j_sync.py`)

The projection is built from the same rows and the same `build_knowledge_graph` call as the in-memory path, so Neo4j holds exactly the nodes and edges that Postgres walks.

| Nodes (all also `:ChowkidarEntity`) | Key properties |
|---|---|
| `:Company` | name, country, sector |
| `:Supplier` | name, **tier**, country, category, risk_level |
| `:Buyer` | name, country |
| `:Policy` | name, policy_type, version, owner |
| `:Signal` | title, signal_type, severity, jurisdiction, published_at, url |
| `:Obligation` | title, jurisdiction, obligation_type, applies_to, effective_date |
| `:Risk` | title, category, score, priority, status, verification_status |
| `:Source` | name, stream_key, source_type, jurisdiction, connector_key |

Every node also has `id` (the Graph RAG node id, e.g. `supplier:<uuid>`), `workspace` (the company id), `key` (`<workspace>|<id>`), `label`, `detail` and `sync_run`.

Relationships, in their stored direction: `(Company)-[:SOURCES_FROM]->(Supplier)`, `(Supplier)-[:SUPPLIES]->(Supplier)` (tier chain), `(Supplier)-[:PRODUCES_FOR]->(Buyer)`, `(Company)-[:SELLS_TO]->(Buyer)`, `(Company)-[:GOVERNED_BY]->(Policy)`, `(Signal)-[:MENTIONS]->(Supplier)`, `(Signal)-[:CREATES_OBLIGATION]->(Obligation)`, `(Risk)-[:AFFECTS]->(Supplier)`, `(Risk)-[:ARISES_FROM]->(Obligation)`, `(Risk)-[:CITES_EVIDENCE_FROM]->(Signal)`, `(Supplier|Buyer)-[:NAMED_IN]->(Policy)`, `(Obligation)-[:ADDRESSED_BY {inferred: true}]->(Policy)` and `(Source)-[:PUBLISHED]->(Signal)` (lineage only; traversal does not follow it). Each relationship has `label`, `inferred`, `source_id`, `target_id`, `ord` (its insertion order in the in-memory graph), `workspace` and `sync_run`.

Each sync does the following:

1. Creates the constraints and indexes if they do not exist (`ChowkidarEntity.key` unique, `ChowkidarSync.workspace` unique, indexes on `workspace` and `(workspace, id)`).
2. Writes nodes with `UNWIND $rows AS row MERGE (n:ChowkidarEntity {key: row.key}) SET n = row.props, n:<Label>, ...`, in batches of 500.
3. Writes relationships the same way, one statement per relationship type.
4. Deletes the workspace's nodes and relationships whose `sync_run` is not the current run.
5. Records `synced_at` on a `:ChowkidarSync` node.

Re-running a sync changes nothing. When Neo4j is enabled, a background task refreshes the projection after each `POST /api/v1/pipeline/run`, so the refresh never runs on the request path. Source syncs do not trigger it. Run `make graph-sync` after ingesting new signals.

### Traversal (`apps/api/app/graph/neo4j_traversal.py`)

```cypher
UNWIND $starts AS start_key
MATCH (s:ChowkidarEntity {key: start_key})
MATCH p = (s)-[:SOURCES_FROM|SUPPLIES|PRODUCES_FOR|SELLS_TO|GOVERNED_BY|MENTIONS|
               CREATES_OBLIGATION|AFFECTS|ARISES_FROM|CITES_EVIDENCE_FROM|NAMED_IN|ADDRESSED_BY*1..2]-(n:ChowkidarEntity)
WHERE n <> s AND none(x IN nodes(p)[1..-1] WHERE x:Company)
WITH s, n, p ORDER BY length(p), [r IN relationships(p) | r.ord]
WITH s, n, collect(p)[0] AS best
RETURN s.id AS start, n.id AS node, length(best) AS hop,
       [x IN nodes(best) | x.id] AS path,
       [r IN relationships(best) | {source: r.source_id, target: r.target_id, label: r.label, inferred: r.inferred}] AS edges
```

- **Hop bound.** The `*1..N` bound is the requested 1–3 hops. Cypher cannot take a parameter there, so the value is validated as an integer from 1 to 3 and written into the query.
- **Company hub.** `none(... x:Company)` stops paths from passing *through* the company node. This matches the in-memory rule that the company is reached but never expanded.
- **Tie-breaking.** For each reached node the shortest path wins. Ties go to the smallest list of `ord` values, which is exactly the breadth-first discovery order, so the parent of each node (and therefore every readable path) matches the Postgres walk.

The rows are converted back into the same per-seed walks that `traverse()` returns.

Excerpt of the output for SinoFab, 2 hops, on the seeded data (5 of the 7 rows returned):

```
hop  kind        node                                                                 via
1    Company     Padma Apparel Ltd.                                                   [SOURCES_FROM]
1    Risk        Potential UFLPA ownership match requires enhanced due diligence      [AFFECTS]
1    Signal      Potential UFLPA name match in chemical supplier ownership chain      [MENTIONS]
2    Obligation  Screen suppliers for restricted-party and ownership matches          [MENTIONS, CREATES_OBLIGATION]
2    Risk        Cotton origin documentation is incomplete for US-bound order LT-4412 [MENTIONS, CITES_EVIDENCE_FROM]
```

### Fallback

The traversal and the `/graph` view use Postgres, and say so in `graph_backend_note` / `backend_note`, when:

- `NEO4J_URI` is empty (`neo4j_not_configured`);
- Neo4j cannot be reached (`neo4j_unreachable`), after which it is skipped for `NEO4J_RETRY_COOLDOWN_SECONDS`;
- a query fails (`neo4j_error`);
- a seed node that has edges in Postgres is missing from Neo4j, or Neo4j returns a node Postgres no longer has (`projection_stale`);
- the workspace has no projection yet (`projection_empty`, `/graph` only).

Stale detection only checks the seeds and the nodes that come back. If new edges were added to Postgres after the last sync, Neo4j will not show them until the next sync.

### Parity results

`make graph-parity` runs each Search-page suggestion through retrieval and resolves its seeds. For hops 1, 2 and 3, it compares every seed's Postgres walk with its Neo4j walk (reached nodes, hop and parent), then compares the fused subgraph and the readable paths.

Local run on 2026-12-10 against `neo4j:5.26-community`, on a freshly migrated and seeded database with `EMBEDDING_MODE=mock`:

- **Initial sync:** 56 nodes (Company 1, Supplier 8, Buyer 2, Policy 10, Signal 11, Obligation 11, Risk 8, Source 5) and 87 relationships. A second run wrote the same counts and deleted 0 stale items.
- **After one mock pipeline run:** the background refresh brought the projection to 61 nodes and 94 relationships.
- **Parity:** **24/24 query × hop cases were identical**, both before and after the pipeline run. The queries were export proceeds, forced labour, CSDDD due diligence, port strike, factory safety, UFLPA entity list, SinoFab ownership and Dhaka Knit risks, each at 1, 2 and 3 hops.
- **Fallback:** with Neo4j stopped, `/api/v1/search/graph` returned `graph_backend=postgres` and `graph_backend_note=neo4j_unreachable`. The first request waited for the 3 s connect timeout; later requests were immediate. The `/api/v1/graph` output was byte-identical on both backends.

The first parity run found 5 differing cases. That run showed that the keyword-inferred obligation → policy edges depended on which signals a query's retrieval happened to load, because those extra nodes shifted the IDF weights. Unconnected retrieved signals are now added after edge inference, so inferred edges no longer change from query to query on either backend.

Seeded demo data has no `SUPPLIES` (tier-chain) edges. The unit tests and the integration test cover them with a small supply chain that has a tier-3 → tier-2 link. `tests/test_neo4j_graph.py` checks the Cypher rules against a brute-force path enumerator for every node at 1–3 hops. Its integration test (skipped unless `NEO4J_URI` is set) projects that supply chain into a real Neo4j, compares every walk, and checks idempotency and stale-node deletion.
