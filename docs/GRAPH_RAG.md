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
