from __future__ import annotations

import math
import statistics
from collections.abc import AsyncIterator, Iterator
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from app.db.session import get_session
from app.db.warehouse import AnalyticalWarehouse, Snapshot, get_warehouse
from app.main import app
from app.services import insights
from app.services.insights import (
    detect_signal_anomalies,
    poisson_lower_tail,
    poisson_upper_tail,
    quantile,
    score_distribution,
    supplier_concentration,
)

AS_OF = date(2026, 11, 30)


def _series(
    values: list[int], *, source: str = "GDELT", key: str = "gdelt", end: date = AS_OF
) -> list[tuple[str, str, date, int]]:
    start = end - timedelta(days=len(values) - 1)
    return [
        (source, key, start + timedelta(days=i), v) for i, v in enumerate(values) if v
    ]


# --- probability helpers ----------------------------------------------------


def test_poisson_tails_match_closed_form() -> None:
    lam = 2.0
    # P(X >= 3) = 1 - e^-2 (1 + 2 + 2)
    assert poisson_upper_tail(3, lam) == pytest.approx(1 - math.exp(-2) * 5)
    assert poisson_lower_tail(0, lam) == pytest.approx(math.exp(-2))
    assert poisson_upper_tail(0, lam) == 1.0
    assert poisson_upper_tail(1, 0.0) == 0.0


def test_quantile_matches_linear_interpolation() -> None:
    values = [10.0, 20.0, 30.0, 40.0]
    assert quantile(values, 0.5) == 25.0
    assert quantile(values, 0.25) == 17.5
    assert quantile(values, 0.9) == pytest.approx(37.0)


# --- anomaly detection ------------------------------------------------------


def test_zscore_flags_a_known_spike_in_a_busy_source() -> None:
    # 30 days oscillating 9/10/11 (mean 10, sd ~0.83), then a 40-signal day.
    base = [9, 10, 11] * 10
    report = detect_signal_anomalies(_series([*base, 40]), as_of=AS_OF)
    assert len(report.anomalies) == 1
    spike = report.anomalies[0]
    assert spike.day == AS_OF
    assert spike.direction == "spike"
    assert spike.method == "zscore"
    assert spike.observed == 40
    window = base[-insights.BASELINE_WINDOW_DAYS :]
    expected_z = (40 - statistics.fmean(window)) / max(
        statistics.stdev(window), insights.MIN_STDEV
    )
    assert spike.z_score == pytest.approx(expected_z, abs=1e-3)
    assert spike.z_score is not None and spike.z_score >= insights.Z_SCORE_THRESHOLD
    assert "standard deviations above" in spike.explanation
    assert report.sources[0].status == "anomaly"


def test_zscore_flags_a_feed_that_goes_quiet() -> None:
    base = [9, 10, 11] * 10
    report = detect_signal_anomalies(_series([*base, 0]), as_of=AS_OF)
    assert [a.direction for a in report.anomalies] == ["drop"]
    assert report.anomalies[0].observed == 0


def test_normal_variation_is_not_flagged() -> None:
    base = [8, 12, 9, 11, 10, 13, 7] * 6
    report = detect_signal_anomalies(_series(base), as_of=AS_OF)
    assert report.anomalies == []
    assert report.sources[0].status == "ok"


def test_poisson_flags_a_burst_in_a_sparse_source() -> None:
    # A source that publishes about once a fortnight suddenly logs 6 in a day.
    sparse = [0] * 40
    sparse[5] = 1
    sparse[20] = 1
    sparse[33] = 1
    report = detect_signal_anomalies(
        _series([*sparse, 6], source="EUR-Lex", key="eu_eurlex"), as_of=AS_OF
    )
    assert len(report.anomalies) == 1
    burst = report.anomalies[0]
    assert burst.method == "poisson"
    assert burst.direction == "spike"
    assert burst.p_value is not None and burst.p_value <= insights.POISSON_TAIL_ALPHA
    # Rate uses the pseudo-count: (1 + 0.5) / 14 days in the trailing window.
    assert burst.expected == pytest.approx(
        (1 + insights.POISSON_RATE_PSEUDOCOUNT) / insights.BASELINE_WINDOW_DAYS, abs=1e-3
    )
    assert "Poisson" in burst.explanation


def test_two_signals_in_a_sparse_source_are_below_the_spike_floor() -> None:
    sparse = [0] * 40
    report = detect_signal_anomalies(_series([1, *sparse, 2]), as_of=AS_OF)
    assert report.anomalies == []


def test_short_history_is_reported_as_insufficient() -> None:
    report = detect_signal_anomalies(_series([3, 0, 9]), as_of=AS_OF)
    assert report.anomalies == []
    assert report.sources[0].status == "insufficient_history"


def test_days_before_the_first_signal_are_not_quiet_days() -> None:
    # Only three days of history: even though the lookback is 90 days, the
    # source must not get a baseline of zeros from before it existed.
    report = detect_signal_anomalies(_series([1, 1, 25]), as_of=AS_OF)
    assert report.anomalies == []


def test_sources_are_evaluated_independently() -> None:
    busy = _series([*([9, 10, 11] * 10), 40])
    quiet = _series([0, 1, 0, 0, 1, 0, 0, 0, 0, 1] * 3, source="BB", key="bd_bank")
    report = detect_signal_anomalies(busy + quiet, as_of=AS_OF)
    statuses = {s.stream_key: s.status for s in report.sources}
    assert statuses == {"gdelt": "anomaly", "bd_bank": "ok"}


def test_a_source_silent_for_the_whole_lookback_is_inactive() -> None:
    old = [("BB", "bd_bank", AS_OF - timedelta(days=200), 4)]
    report = detect_signal_anomalies(old, as_of=AS_OF)
    assert report.anomalies == []
    assert report.sources[0].status == "inactive"
    assert report.sources[0].total_signals == 0


# --- score distribution and concentration -----------------------------------


def test_score_distribution_flags_iqr_outliers() -> None:
    rows = [(f"r{i}", f"Risk {i}", s) for i, s in enumerate([40, 42, 44, 45, 46, 48, 50, 99])]
    dist = score_distribution(rows)
    assert dist.count == 8
    assert dist.median == 45.5
    assert dist.p25 == pytest.approx(43.5)
    assert dist.p75 == pytest.approx(48.5)
    assert dist.upper_fence == pytest.approx(56.0)
    assert [(o.risk_id, o.side) for o in dist.outliers] == [("r7", "high")]
    assert dist.mean == pytest.approx(51.75)


def test_score_distribution_handles_empty_input() -> None:
    assert score_distribution([]).count == 0


def test_hhi_concentration_bands() -> None:
    even = [
        {"supplier_id": f"s{i}", "name": f"S{i}", "tier": 1, "open_risks": 1, "total_score": 50}
        for i in range(10)
    ]
    spread = supplier_concentration(even)
    assert spread.hhi == pytest.approx(1000.0)
    assert spread.band == "unconcentrated"
    assert spread.effective_suppliers == pytest.approx(10.0)

    lopsided = supplier_concentration(
        [
            {"supplier_id": "a", "name": "A", "tier": 1, "open_risks": 3, "total_score": 300},
            {"supplier_id": "b", "name": "B", "tier": 2, "open_risks": 1, "total_score": 100},
            {"supplier_id": "c", "name": "C", "tier": 3, "open_risks": 0, "total_score": 0},
        ]
    )
    # Shares 0.75 and 0.25 -> 5625 + 625 = 6250.
    assert lopsided.hhi == pytest.approx(6250.0)
    assert lopsided.band == "high"
    assert lopsided.supplier_count == 2
    assert lopsided.top_share == 0.75

    assert supplier_concentration([]).band == "none"


# --- warehouse + API --------------------------------------------------------


T0 = datetime(2026, 11, 1, 9, 0)


def _snapshot() -> Snapshot:
    suppliers = [
        ("s1", None, "Dhaka Knit", "Bangladesh", 1, "apparel", "active", "high", T0),
        ("s2", None, "Cotton Growers", "India", 3, "cotton", "active", "medium", T0),
    ]
    risks = [
        ("r1", "Forced labour", "regulatory", "critical", "likely", "severe", 100.0,
         "critical", "open", 0.9, "verified", "s2", "Cotton Growers", 3, "India", "US", T0, T0),
        ("r2", "CSDDD gap", "regulatory", "high", "possible", "significant", 75.0,
         "high", "open", 0.8, "verified", "s1", "Dhaka Knit", 1, "Bangladesh", "EU", T0, T0),
        ("r3", "Wage audit", "labour", "high", "possible", "moderate", 70.0,
         "high", "closed", 0.7, "verified", "s1", "Dhaka Knit", 1, "Bangladesh", "EU", T0, T0),
    ]
    signals = []
    # GDELT: 30 days at ~10 a day, then 40 on the last day.
    day0 = datetime(2026, 10, 31, 8, 0)
    n = 0
    for offset, count in enumerate([*([9, 10, 11] * 10), 40]):
        for _ in range(count):
            n += 1
            ts = day0 + timedelta(days=offset)
            signals.append(
                (f"g{n}", "GDELT", "gdelt", None, "News", "BD", "news", "medium", "new",
                 ts, ts)
            )
    return {
        "warehouse_suppliers": suppliers,
        "warehouse_risks": risks,
        "warehouse_signals": signals,
        "warehouse_audit": [],
    }


@pytest.fixture
def warehouse(tmp_path: Path) -> Iterator[AnalyticalWarehouse]:
    wh = AnalyticalWarehouse(":memory:", export_dir=tmp_path)
    wh.load_snapshot(_snapshot())
    yield wh
    wh.close()


def test_warehouse_insights_end_to_end(warehouse: AnalyticalWarehouse) -> None:
    result = warehouse.insights(as_of=AS_OF)
    anomalies = result["signal_volume"]["anomalies"]
    assert len(anomalies) == 1
    assert anomalies[0]["day"] == AS_OF
    assert anomalies[0]["observed"] == 40
    assert result["score_distribution"]["count"] == 3
    assert result["score_distribution"]["median"] == 75.0
    # Open-risk score: Cotton Growers 100, Dhaka Knit 75 (closed risk excluded).
    concentration = result["concentration"]
    assert concentration["supplier_count"] == 2
    assert concentration["hhi"] == pytest.approx(
        round(((100 / 175) ** 2 + (75 / 175) ** 2) * 10_000, 1)
    )
    cells = {(c["severity"], c["likelihood"]): c for c in result["heatmap"]}
    assert cells[("high", "possible")]["risk_count"] == 2
    assert cells[("high", "possible")]["open_count"] == 1


def test_warehouse_insights_on_empty_snapshot(tmp_path: Path) -> None:
    wh = AnalyticalWarehouse(":memory:", export_dir=tmp_path)
    try:
        result = wh.insights(as_of=AS_OF)
    finally:
        wh.close()
    assert result["signal_volume"]["anomalies"] == []
    assert result["score_distribution"]["count"] == 0
    assert result["concentration"]["band"] == "none"
    assert result["heatmap"] == []


@pytest.fixture
async def client(warehouse: AnalyticalWarehouse) -> AsyncIterator[httpx.AsyncClient]:
    async def no_session() -> AsyncIterator[None]:
        yield None

    app.dependency_overrides[get_warehouse] = lambda: warehouse
    app.dependency_overrides[get_session] = no_session
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            yield http
    finally:
        app.dependency_overrides.pop(get_warehouse, None)
        app.dependency_overrides.pop(get_session, None)


async def test_insights_endpoint_requires_auth_and_returns_anomaly(
    client: httpx.AsyncClient,
) -> None:
    assert (await client.get("/api/v1/warehouse/insights")).status_code == 401
    response = await client.get(
        "/api/v1/warehouse/insights",
        params={"as_of": AS_OF.isoformat()},
        headers={"X-Demo-Role": "viewer"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["as_of"] == AS_OF.isoformat()
    anomaly = payload["signal_volume"]["anomalies"][0]
    assert anomaly["source"] == "GDELT"
    assert anomaly["method"] == "zscore"
    assert payload["thresholds"]["z_score_threshold"] == insights.Z_SCORE_THRESHOLD


async def test_preset_view_get_endpoint_is_analyst_only(client: httpx.AsyncClient) -> None:
    viewer = await client.get(
        "/api/v1/warehouse/views/supplier_exposure", headers={"X-Demo-Role": "viewer"}
    )
    assert viewer.status_code == 403
    ok = await client.get(
        "/api/v1/warehouse/views/supplier_exposure", headers={"X-Demo-Role": "analyst"}
    )
    assert ok.status_code == 200
    assert ok.json()["view"] == "supplier_exposure"
    unknown = await client.get(
        "/api/v1/warehouse/views/users", headers={"X-Demo-Role": "analyst"}
    )
    assert unknown.status_code == 422
