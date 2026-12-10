"""Statistical insights over the DuckDB warehouse snapshot.

Three analyses, all deterministic and explainable:

1. **Signal-volume anomaly detection** per monitored source, over daily signal
   counts. Each day is compared with a trailing baseline of the preceding
   days. When the baseline is large enough for a normal approximation, a
   z-score (mean / sample standard deviation) is used. For sparse sources,
   where most days have zero or one signal and a z-score is meaningless, the
   day's count is tested against a Poisson distribution with the baseline
   rate instead, using the exact upper or lower tail probability.
2. **Risk-score distribution statistics**: count, mean, median, standard
   deviation, quartiles, p90, and Tukey IQR fences with the risks that fall
   outside them.
3. **Supplier exposure concentration**: the Herfindahl-Hirschman index (HHI)
   of each supplier's share of total open-risk score.

Thresholds are named module constants so they can be reviewed and tuned in one
place. Nothing here calls a model; every flag carries the numbers that caused
it so a human can check the reasoning.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

# --- Anomaly detection thresholds -------------------------------------------

#: Days evaluated, counting back from the as-of date.
LOOKBACK_DAYS = 90
#: Trailing days that form the baseline for each evaluated day.
BASELINE_WINDOW_DAYS = 14
#: A day is only evaluated when at least this many baseline days exist.
MIN_BASELINE_DAYS = 7
#: Baseline mean at or above which the z-score method is used; below it the
#: counts are too small for a normal approximation and the Poisson test is used.
SMALL_COUNT_MEAN_THRESHOLD = 5.0
#: |z| at or above which a day is flagged (z-score method).
Z_SCORE_THRESHOLD = 3.0
#: Floor on the baseline standard deviation, so a perfectly flat baseline does
#: not turn a one-signal change into an infinite z-score.
MIN_STDEV = 1.0
#: One-sided tail probability at or below which a day is flagged (Poisson
#: method). 0.001 is roughly the one-sided tail of z = 3.1.
POISSON_TAIL_ALPHA = 0.001
#: Pseudo-count added to the baseline total before estimating the Poisson rate,
#: so a run of zero-signal days gives a small positive rate, not zero.
POISSON_RATE_PSEUDOCOUNT = 0.5
#: A spike needs at least this many signals on the day, whatever the method.
MIN_SPIKE_COUNT = 3

# --- Score distribution and concentration -----------------------------------

#: Tukey fence multiplier for IQR outliers.
IQR_OUTLIER_K = 1.5
#: HHI bands on a 0-10,000 scale, as in the 2010 US Horizontal Merger
#: Guidelines: below 1,500 unconcentrated, 1,500-2,500 moderate, above high.
HHI_MODERATE = 1500.0
HHI_HIGH = 2500.0

Direction = Literal["spike", "drop"]
Method = Literal["zscore", "poisson"]
SourceStatus = Literal["ok", "anomaly", "inactive", "insufficient_history"]
ConcentrationBand = Literal["none", "unconcentrated", "moderate", "high"]


@dataclass(frozen=True)
class SignalAnomaly:
    source: str
    stream_key: str
    day: date
    direction: Direction
    method: Method
    observed: int
    expected: float
    baseline_days: int
    baseline_stdev: float | None
    z_score: float | None
    p_value: float | None
    threshold: float
    explanation: str


@dataclass(frozen=True)
class SourceVolume:
    source: str
    stream_key: str
    status: SourceStatus
    days_observed: int
    total_signals: int
    latest_count: int
    baseline_mean: float | None
    anomaly_count: int


@dataclass(frozen=True)
class AnomalyReport:
    as_of: date
    lookback_days: int
    baseline_window_days: int
    sources: list[SourceVolume]
    anomalies: list[SignalAnomaly]


@dataclass(frozen=True)
class ScoreOutlier:
    risk_id: str
    title: str
    score: float
    side: Literal["high", "low"]


@dataclass(frozen=True)
class ScoreDistribution:
    count: int
    mean: float | None = None
    median: float | None = None
    stdev: float | None = None
    minimum: float | None = None
    maximum: float | None = None
    p25: float | None = None
    p75: float | None = None
    p90: float | None = None
    iqr: float | None = None
    lower_fence: float | None = None
    upper_fence: float | None = None
    outliers: list[ScoreOutlier] = field(default_factory=list)


@dataclass(frozen=True)
class ConcentrationShare:
    supplier_id: str
    name: str
    tier: int | None
    open_risks: int
    total_score: float
    share: float


@dataclass(frozen=True)
class Concentration:
    hhi: float
    band: ConcentrationBand
    effective_suppliers: float | None
    supplier_count: int
    top_share: float | None
    shares: list[ConcentrationShare]


# --- Probability helpers ----------------------------------------------------


def poisson_upper_tail(k: int, lam: float) -> float:
    """P(X >= k) for X ~ Poisson(lam), computed exactly from the lower sum."""
    if k <= 0:
        return 1.0
    if lam <= 0:
        return 0.0
    term = math.exp(-lam)
    cumulative = term
    for i in range(1, k):
        term *= lam / i
        cumulative += term
    return max(0.0, 1.0 - cumulative)


def poisson_lower_tail(k: int, lam: float) -> float:
    """P(X <= k) for X ~ Poisson(lam)."""
    if k < 0:
        return 0.0
    if lam <= 0:
        return 1.0
    term = math.exp(-lam)
    cumulative = term
    for i in range(1, k + 1):
        term *= lam / i
        cumulative += term
    return min(1.0, cumulative)


def quantile(sorted_values: list[float], q: float) -> float:
    """Linear-interpolation quantile (same definition as DuckDB quantile_cont)."""
    if not sorted_values:
        raise ValueError("quantile of an empty sequence")
    position = (len(sorted_values) - 1) * q
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    weight = position - lower
    return sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight


# --- 1. Signal-volume anomalies ---------------------------------------------


def _explain(
    source: str,
    day: date,
    direction: Direction,
    method: Method,
    observed: int,
    expected: float,
    baseline_days: int,
    z_score: float | None,
    p_value: float | None,
) -> str:
    noun = "signal" if observed == 1 else "signals"
    head = (
        f"{source} logged {observed} {noun} on {day.isoformat()}, against an expected "
        f"{expected:.1f} per day over the previous {baseline_days} days."
    )
    if method == "zscore" and z_score is not None:
        word = "above" if direction == "spike" else "below"
        return (
            f"{head} That is {abs(z_score):.1f} standard deviations {word} the baseline "
            f"(flag threshold {Z_SCORE_THRESHOLD:g})."
        )
    chance = f"{p_value:.2g}" if p_value is not None else "n/a"
    if direction == "spike":
        return (
            f"{head} At that rate, a day this busy has a probability of {chance} "
            f"(Poisson; flag threshold {POISSON_TAIL_ALPHA:g})."
        )
    return (
        f"{head} At that rate, a day this quiet has a probability of {chance} "
        f"(Poisson; flag threshold {POISSON_TAIL_ALPHA:g}). The feed may have stalled."
    )


def _evaluate_day(
    source: str,
    stream_key: str,
    day: date,
    observed: int,
    baseline: list[int],
) -> SignalAnomaly | None:
    n = len(baseline)
    mean = sum(baseline) / n
    if mean >= SMALL_COUNT_MEAN_THRESHOLD:
        stdev = statistics.stdev(baseline) if n > 1 else 0.0
        z = (observed - mean) / max(stdev, MIN_STDEV)
        if z >= Z_SCORE_THRESHOLD and observed >= MIN_SPIKE_COUNT:
            direction: Direction = "spike"
        elif z <= -Z_SCORE_THRESHOLD:
            direction = "drop"
        else:
            return None
        return SignalAnomaly(
            source=source,
            stream_key=stream_key,
            day=day,
            direction=direction,
            method="zscore",
            observed=observed,
            expected=round(mean, 3),
            baseline_days=n,
            baseline_stdev=round(stdev, 3),
            z_score=round(z, 3),
            p_value=None,
            threshold=Z_SCORE_THRESHOLD,
            explanation=_explain(source, day, direction, "zscore", observed, mean, n, z, None),
        )

    rate = (sum(baseline) + POISSON_RATE_PSEUDOCOUNT) / n
    if observed >= MIN_SPIKE_COUNT and observed > rate:
        p = poisson_upper_tail(observed, rate)
        direction = "spike"
    elif observed < rate:
        p = poisson_lower_tail(observed, rate)
        direction = "drop"
    else:
        return None
    if p > POISSON_TAIL_ALPHA:
        return None
    return SignalAnomaly(
        source=source,
        stream_key=stream_key,
        day=day,
        direction=direction,
        method="poisson",
        observed=observed,
        expected=round(rate, 3),
        baseline_days=n,
        baseline_stdev=None,
        z_score=None,
        p_value=float(f"{p:.3g}"),
        threshold=POISSON_TAIL_ALPHA,
        explanation=_explain(source, day, direction, "poisson", observed, rate, n, None, p),
    )


def detect_signal_anomalies(
    daily_counts: list[tuple[str, str, date, int]],
    *,
    as_of: date,
) -> AnomalyReport:
    """Flag unusual days in each source's daily signal volume.

    ``daily_counts`` holds ``(source_name, stream_key, day, count)`` rows for
    days with at least one signal. Missing days count as zero, but only from
    the source's first signal onwards: days before a source produced anything
    are not treated as quiet days.
    """
    window_start = as_of - timedelta(days=LOOKBACK_DAYS - 1)
    by_source: dict[tuple[str, str], dict[date, int]] = {}
    first_seen: dict[tuple[str, str], date] = {}
    for name, key, day, count in daily_counts:
        ident = (name, key)
        first_seen[ident] = min(first_seen.get(ident, day), day)
        if window_start - timedelta(days=BASELINE_WINDOW_DAYS) <= day <= as_of:
            series = by_source.setdefault(ident, {})
            series[day] = series.get(day, 0) + int(count)
    for ident in first_seen:
        by_source.setdefault(ident, {})

    volumes: list[SourceVolume] = []
    anomalies: list[SignalAnomaly] = []
    for ident in sorted(by_source):
        name, key = ident
        counts = by_source[ident]
        start = first_seen.get(ident)
        if start is None or start > as_of:
            volumes.append(SourceVolume(name, key, "insufficient_history", 0, 0, 0, None, 0))
            continue
        # Dense series from first signal (or the baseline before the window).
        series_start = max(start, window_start - timedelta(days=BASELINE_WINDOW_DAYS))
        days = [series_start + timedelta(days=i) for i in range((as_of - series_start).days + 1)]
        values = [counts.get(day, 0) for day in days]
        found: list[SignalAnomaly] = []
        evaluated = 0
        last_baseline: list[int] | None = None
        for index, day in enumerate(days):
            if day < window_start:
                continue
            baseline = values[max(0, index - BASELINE_WINDOW_DAYS) : index]
            if len(baseline) < MIN_BASELINE_DAYS:
                continue
            evaluated += 1
            last_baseline = baseline
            anomaly = _evaluate_day(name, key, day, values[index], baseline)
            if anomaly is not None:
                found.append(anomaly)
        in_window = [v for d, v in zip(days, values, strict=True) if d >= window_start]
        status: SourceStatus
        if evaluated == 0:
            status = "insufficient_history"
        elif found:
            status = "anomaly"
        elif sum(in_window) == 0:
            status = "inactive"  # no signals at all in the lookback window
        else:
            status = "ok"
        volumes.append(
            SourceVolume(
                source=name,
                stream_key=key,
                status=status,
                days_observed=len(in_window),
                total_signals=sum(in_window),
                latest_count=values[-1],
                baseline_mean=(
                    round(sum(last_baseline) / len(last_baseline), 3) if last_baseline else None
                ),
                anomaly_count=len(found),
            )
        )
        anomalies.extend(found)

    anomalies.sort(key=lambda a: (a.day, a.source), reverse=True)
    return AnomalyReport(
        as_of=as_of,
        lookback_days=LOOKBACK_DAYS,
        baseline_window_days=BASELINE_WINDOW_DAYS,
        sources=volumes,
        anomalies=anomalies,
    )


# --- 2. Risk-score distribution ---------------------------------------------


def score_distribution(risks: Sequence[tuple[str, str, float]]) -> ScoreDistribution:
    """Summarize ``(risk_id, title, score)`` rows and flag Tukey IQR outliers."""
    if not risks:
        return ScoreDistribution(count=0)
    scores = sorted(float(score) for _, _, score in risks)
    p25 = quantile(scores, 0.25)
    p75 = quantile(scores, 0.75)
    iqr = p75 - p25
    lower = p25 - IQR_OUTLIER_K * iqr
    upper = p75 + IQR_OUTLIER_K * iqr
    outliers = [
        ScoreOutlier(rid, title, float(score), "high" if score > upper else "low")
        for rid, title, score in risks
        if score > upper or score < lower
    ]
    outliers.sort(key=lambda o: o.score, reverse=True)
    return ScoreDistribution(
        count=len(scores),
        mean=round(statistics.fmean(scores), 2),
        median=round(statistics.median(scores), 2),
        stdev=round(statistics.stdev(scores), 2) if len(scores) > 1 else None,
        minimum=scores[0],
        maximum=scores[-1],
        p25=round(p25, 2),
        p75=round(p75, 2),
        p90=round(quantile(scores, 0.9), 2),
        iqr=round(iqr, 2),
        lower_fence=round(lower, 2),
        upper_fence=round(upper, 2),
        outliers=outliers,
    )


# --- 3. Supplier concentration ----------------------------------------------


def supplier_concentration(
    exposure_rows: list[dict[str, Any]],
) -> Concentration:
    """HHI of suppliers' shares of total open-risk score (0-10,000 scale)."""
    positive = [row for row in exposure_rows if float(row.get("total_score") or 0) > 0]
    total = sum(float(row["total_score"]) for row in positive)
    if total <= 0:
        return Concentration(0.0, "none", None, 0, None, [])
    shares = [
        ConcentrationShare(
            supplier_id=str(row["supplier_id"]),
            name=str(row.get("name") or ""),
            tier=row.get("tier"),
            open_risks=int(row.get("open_risks") or 0),
            total_score=float(row["total_score"]),
            share=round(float(row["total_score"]) / total, 4),
        )
        for row in positive
    ]
    shares.sort(key=lambda s: s.total_score, reverse=True)
    fraction_hhi = sum((float(row["total_score"]) / total) ** 2 for row in positive)
    hhi = round(fraction_hhi * 10_000, 1)
    band: ConcentrationBand = (
        "high" if hhi > HHI_HIGH else "moderate" if hhi >= HHI_MODERATE else "unconcentrated"
    )
    return Concentration(
        hhi=hhi,
        band=band,
        effective_suppliers=round(1 / fraction_hhi, 2),
        supplier_count=len(shares),
        top_share=shares[0].share,
        shares=shares,
    )


def thresholds() -> dict[str, float]:
    """The named constants, echoed in API responses so a reader can check flags."""
    return {
        "lookback_days": LOOKBACK_DAYS,
        "baseline_window_days": BASELINE_WINDOW_DAYS,
        "min_baseline_days": MIN_BASELINE_DAYS,
        "small_count_mean_threshold": SMALL_COUNT_MEAN_THRESHOLD,
        "z_score_threshold": Z_SCORE_THRESHOLD,
        "min_stdev": MIN_STDEV,
        "poisson_tail_alpha": POISSON_TAIL_ALPHA,
        "poisson_rate_pseudocount": POISSON_RATE_PSEUDOCOUNT,
        "min_spike_count": MIN_SPIKE_COUNT,
        "iqr_outlier_k": IQR_OUTLIER_K,
        "hhi_moderate": HHI_MODERATE,
        "hhi_high": HHI_HIGH,
    }


def today_utc() -> date:
    return datetime.now(UTC).date()


def to_dict(value: Any) -> dict[str, Any]:
    return asdict(value)
