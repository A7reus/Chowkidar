# Analytical warehouse (DuckDB)

PostgreSQL stays the system of record. `apps/api/app/db/warehouse.py` keeps a columnar snapshot of the analytics tables (`warehouse_risks`, `warehouse_signals`, `warehouse_suppliers`, `warehouse_audit`) in an in-process DuckDB database, so OLAP queries and exports never load the operational database. The snapshot refreshes on demand and whenever it is older than `WAREHOUSE_SYNC_TTL_SECONDS`.

| Endpoint | Role | What it does |
|---|---|---|
| `GET /api/v1/warehouse/summary` | any | DuckDB version, tables, row counts, last sync |
| `POST /api/v1/warehouse/sync` | analyst, admin | Force a snapshot refresh |
| `POST /api/v1/warehouse/query` | analyst, admin | `{"view": "risk_distribution" \| "audit_integrity" \| "supplier_exposure"}`; admins may send `{"sql": "SELECT ..."}` |
| `POST /api/v1/warehouse/export` | analyst, admin (`audit_events`: admin only) | `{"table": "risks" \| "audit_events" \| "signals" \| "suppliers", "format": "parquet" \| "csv"}` |
| `GET /api/v1/warehouse/exports/{file}` | analyst, admin (audit exports: admin only) | Download an export |
| `GET /api/v1/warehouse/insights` | any | Signal-volume anomalies, risk-score statistics, supplier concentration and the severity x likelihood matrix (`?as_of=YYYY-MM-DD`, `?refresh=true`) |
| `GET /api/v1/warehouse/views/{view}` | analyst, admin | Read-only GET form of a preset view (used by the `chowkidar-warehouse` MCP server) |

Ad-hoc SQL runs on a separate in-memory DuckDB copy with file access disabled and its configuration locked. Only a single `SELECT` is accepted, results are capped at `WAREHOUSE_MAX_ROWS`, and queries are cancelled after `WAREHOUSE_QUERY_TIMEOUT_SECONDS`. Set `WAREHOUSE_PATH=./data/warehouse/chowkidar.duckdb` to persist the warehouse between restarts; exports go to `WAREHOUSE_EXPORT_DIR` (git-ignored).

```bash
curl -s -H 'X-Demo-Role: analyst' -H 'Content-Type: application/json' \
  -d '{"view":"risk_distribution"}' http://localhost:8000/api/v1/warehouse/query | jq .
```

## Statistical insights

`apps/api/app/services/insights.py` runs over the DuckDB snapshot (daily counts, scores and the heat-map matrix are aggregated in DuckDB; the tests are plain Python with no model calls). Every threshold is a named constant, echoed in the API response under `thresholds`.

**Signal-volume anomalies (per source, daily counts).** Signals are bucketed by publication date (ingest date if unknown). Days with no signal count as zero, but only from the source's first signal onwards. Each day in the last `LOOKBACK_DAYS` (90) is compared with the previous `BASELINE_WINDOW_DAYS` (14), and needs at least `MIN_BASELINE_DAYS` (7) of history.

- Baseline mean >= `SMALL_COUNT_MEAN_THRESHOLD` (5): z-score against the mean and sample standard deviation (floored at `MIN_STDEV` = 1). Flag if z >= `Z_SCORE_THRESHOLD` (3) (a spike, which also needs at least `MIN_SPIKE_COUNT` = 3 signals) or z <= -3 (a drop, for example a stalled feed).
- Smaller baselines: an exact Poisson tail test, with rate (baseline sum + `POISSON_RATE_PSEUDOCOUNT` 0.5) / days. A spike is flagged when P(X >= observed) <= `POISSON_TAIL_ALPHA` (0.001) and at least 3 signals arrived. A drop is flagged when P(X <= observed) <= 0.001. At these baseline rates a drop is seldom significant, which is intended.
- Source status: `anomaly`, `ok`, `inactive` (no signals in the window) or `insufficient_history`.

Each anomaly returns the observed count, the expected rate, the statistic, the threshold and an English explanation. The dashboard builds its own en/bn sentence from the same fields.

**Risk-score distribution.** Count, mean, median, sample standard deviation, min and max, linear-interpolation quartiles (as in DuckDB `quantile_cont`) and p90, plus Tukey outliers beyond `IQR_OUTLIER_K` (1.5) x IQR.

**Supplier concentration.** The Herfindahl-Hirschman index of each supplier's share of the total open-risk score, on a 0-10,000 scale. The bands follow the 2010 US Horizontal Merger Guidelines: below `HHI_MODERATE` (1,500) unconcentrated, up to `HHI_HIGH` (2,500) moderate, above that high. The response also gives the effective number of suppliers (1/HHI) and the top supplier's share.

**With the seeded demo data** the anomaly result is honestly empty: the 13 fixture signals are sparse and mostly older than the 90-day window. Score statistics and concentration are populated (8 risks, HHI about 2,984, "high", across 4 suppliers). The detector is tested against synthetic series with a known spike, a known drop, a sparse-source burst, normal variation and short histories (`tests/test_insights.py`).

**In the web app**, the dashboard shows a D3-driven severity x likelihood heat-map (`d3-scale`, `d3-scale-chromatic`). Each cell links to `/risks?severity=&likelihood=`. Next to it is the insights card, and below is a supplier exposure treemap (`d3-hierarchy`, squarified, grouped by tier) whose tiles link to `/risks?supplier=`. Both charts have an accessible name, keyboard-focusable linked cells and a visually hidden data table. The app has a single dark theme.

![Risk heat-map, warehouse insights and supplier exposure treemap on the seeded demo](assets/d3-risk-heatmap-insights-treemap-dashboard.png)
