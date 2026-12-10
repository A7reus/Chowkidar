"""Optional Neo4j graph backend.

``neo4j_sync`` projects the relational supply-chain knowledge graph into Neo4j,
``neo4j_traversal`` runs the Graph RAG multi-hop walk as Cypher, and
``backend`` decides at request time whether Neo4j or Postgres serves a graph
read, falling back to Postgres and recording why.
"""
