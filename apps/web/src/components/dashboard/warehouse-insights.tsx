"use client";

import { Activity, CheckCircle2, TrendingDown, TrendingUp } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { SectionHeading } from "@/components/common/page-header";
import type { SignalAnomaly, WarehouseInsights } from "@/lib/api/types";
import { cn, formatDate, formatRelative } from "@/lib/utils";

function fmt(value: number | null | undefined, digits = 1) {
  return value == null ? "—" : value.toFixed(digits);
}

export function useAnomalyExplanation() {
  const t = useTranslations("insights");
  return (anomaly: SignalAnomaly) => {
    const shared = {
      source: anomaly.source,
      observed: anomaly.observed,
      day: formatDate(anomaly.day),
      expected: anomaly.expected.toFixed(1),
      days: anomaly.baseline_days,
      threshold: String(anomaly.threshold),
    };
    if (anomaly.method === "zscore") {
      const z = Math.abs(anomaly.z_score ?? 0).toFixed(1);
      return anomaly.direction === "spike"
        ? t("explainSpikeZ", { ...shared, z })
        : t("explainDropZ", { ...shared, z });
    }
    const p = anomaly.p_value == null ? "—" : anomaly.p_value.toPrecision(2);
    return anomaly.direction === "spike"
      ? t("explainSpikeP", { ...shared, p })
      : t("explainDropP", { ...shared, p });
  };
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-border-soft bg-white/[0.02] px-3 py-2">
      <dt className="text-[9px] uppercase tracking-[0.12em] text-muted-2">{label}</dt>
      <dd className="mt-0.5 font-mono text-sm font-semibold text-slate-100">{value}</dd>
    </div>
  );
}

export function WarehouseInsightsCard({ insights }: { insights: WarehouseInsights }) {
  const t = useTranslations("insights");
  const explain = useAnomalyExplanation();
  const volume = insights.signal_volume;
  const dist = insights.score_distribution;
  const conc = insights.concentration;
  const inactive = volume.sources.filter((source) => source.status === "inactive").length;

  return (
    <div className="panel flex h-full flex-col p-5">
      <SectionHeading
        title={t("insightsTitle")}
        description={t("insightsSub")}
        action={
          insights.synced_at ? (
            <span className="font-mono text-[9px] text-muted-2">
              {t("snapshot", { time: formatRelative(insights.synced_at) })}
            </span>
          ) : undefined
        }
      />

      <section className="mt-4" aria-labelledby="insights-anomalies">
        <div className="flex items-center justify-between gap-2">
          <h3 id="insights-anomalies" className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-200">
            <Activity className="size-3.5 text-accent" aria-hidden="true" />
            {t("anomaliesTitle")}
          </h3>
          <span className="rounded border border-border bg-white/[0.02] px-1.5 py-0.5 font-mono text-[9px] text-muted-2">
            {t("anomalyCount", { count: volume.anomalies.length })}
          </span>
        </div>
        {volume.anomalies.length === 0 ? (
          <div className="mt-2 flex gap-2 rounded-lg border border-border-soft bg-white/[0.02] p-3" role="status">
            <CheckCircle2 className="mt-0.5 size-3.5 shrink-0 text-emerald-400" aria-hidden="true" />
            <div>
              <p className="text-[11px] leading-relaxed text-slate-200">
                {t("noAnomalies", { days: volume.lookback_days })}
              </p>
              <p className="mt-1 text-[10px] text-muted-2">
                {t("noAnomaliesHint", { sources: volume.sources.length, inactive })}
              </p>
            </div>
          </div>
        ) : (
          <ul className="mt-2 space-y-2">
            {volume.anomalies.slice(0, 5).map((anomaly) => {
              const spike = anomaly.direction === "spike";
              const Icon = spike ? TrendingUp : TrendingDown;
              return (
                <li
                  key={`${anomaly.stream_key}-${anomaly.day}`}
                  className={cn(
                    "rounded-lg border p-3",
                    spike ? "border-rose-400/25 bg-rose-400/[0.05]" : "border-amber-400/25 bg-amber-400/[0.05]",
                  )}
                >
                  <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.1em]">
                    <Icon className={cn("size-3.5", spike ? "text-rose-300" : "text-amber-300")} aria-hidden="true" />
                    <span className="text-slate-200">{spike ? t("spike") : t("drop")}</span>
                    <span className="font-normal normal-case tracking-normal text-muted-2">
                      · {anomaly.source} · {formatDate(anomaly.day)}
                    </span>
                  </div>
                  <p className="mt-1.5 text-[11px] leading-relaxed text-slate-300">{explain(anomaly)}</p>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className="mt-4 border-t border-border-soft pt-4" aria-labelledby="insights-scores">
        <h3 id="insights-scores" className="text-[11px] font-semibold text-slate-200">
          {t("scoresTitle")}
        </h3>
        <dl className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
          <Stat label={t("mean")} value={fmt(dist.mean)} />
          <Stat label={t("median")} value={fmt(dist.median)} />
          <Stat label={t("p90")} value={fmt(dist.p90)} />
          <Stat label={t("iqr")} value={fmt(dist.iqr)} />
        </dl>
        {dist.count > 0 ? (
          dist.outliers.length === 0 ? (
            <p className="mt-2 text-[10px] text-muted-2">
              {t("noOutliers", { lower: fmt(dist.lower_fence), upper: fmt(dist.upper_fence) })}
            </p>
          ) : (
            <div className="mt-2">
              <p className="text-[10px] font-medium text-muted">{t("outliers")}</p>
              <ul className="mt-1 space-y-0.5">
                {dist.outliers.map((outlier) => (
                  <li key={outlier.risk_id} className="text-[10px] text-slate-300">
                    <Link href={`/risks/${outlier.risk_id}`} className="hover:text-accent">
                      {t("outlierItem", {
                        title: outlier.title,
                        score: outlier.score.toFixed(1),
                        side: outlier.side,
                      })}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          )
        ) : null}
      </section>

      <section className="mt-4 border-t border-border-soft pt-4" aria-labelledby="insights-concentration">
        <div className="flex items-center justify-between gap-2">
          <h3 id="insights-concentration" className="text-[11px] font-semibold text-slate-200">
            {t("concentrationTitle")}
          </h3>
          {conc.band !== "none" ? (
            <span className="font-mono text-[10px] text-muted">{t("hhi", { value: conc.hhi.toFixed(0) })}</span>
          ) : null}
        </div>
        <p className="mt-1 text-[11px] font-medium text-slate-200">{t(`band_${conc.band}`)}</p>
        {conc.band !== "none" && conc.top_share != null && conc.effective_suppliers != null ? (
          <p className="mt-0.5 text-[10px] leading-relaxed text-muted-2">
            {t("concentrationText", {
              top: `${(conc.top_share * 100).toFixed(0)}%`,
              effective: conc.effective_suppliers.toFixed(1),
            })}
          </p>
        ) : null}
      </section>

      <p className="mt-auto pt-4 text-[9px] leading-relaxed text-muted-2">
        {t("method", { days: volume.baseline_window_days })}
      </p>
    </div>
  );
}
