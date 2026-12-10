# Analytical warehouse (DuckDB)

PostgreSQL stays the system of record. `apps/api/app/db/warehouse.py` keeps a columnar snapshot of the analytics tables (`warehouse_risks`, `warehouse_signals`, `warehouse_suppliers`, `warehouse_audit`) in an in-process DuckDB database, so OLAP queries and exports never load the operational database. The snapshot refreshes on demand and whenever it is older than `WAREHOUSE_SYNC_TTL_SECONDS`.

| Endpoint | Role | What it does |
|---|---|---|
| `GET /api/v1/warehouse/summary` | any | DuckDB version, tables, row counts, last sync |
| `POST /api/v1/warehouse/sync` | analyst, admin | Force a snapshot refresh |
| `POST /api/v1/warehouse/query` | analyst, admin | `{"view": "risk_distribution" \| "audit_integrity" \| "supplier_exposure"}`; admins may send `{"sql": "SELECT ..."}` |
| `POST /api/v1/warehouse/export` | analyst, admin | `{"table": "risks" \| "audit_events" \| "signals" \| "suppliers", "format": "parquet" \| "csv"}` |
| `GET /api/v1/warehouse/exports/{file}` | analyst, admin | Download an export |

Ad-hoc SQL runs on a separate in-memory DuckDB copy with file access disabled and its configuration locked. Only a single `SELECT` is accepted, results are capped at `WAREHOUSE_MAX_ROWS`, and queries are cancelled after `WAREHOUSE_QUERY_TIMEOUT_SECONDS`. Set `WAREHOUSE_PATH=./data/warehouse/chowkidar.duckdb` to persist the warehouse between restarts; exports go to `WAREHOUSE_EXPORT_DIR` (git-ignored).

```bash
curl -s -H 'X-Demo-Role: analyst' -H 'Content-Type: application/json' \
  -d '{"view":"risk_distribution"}' http://localhost:8000/api/v1/warehouse/query | jq .
```
