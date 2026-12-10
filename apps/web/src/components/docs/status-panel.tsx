"use client";

import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  BadgeCheck,
  Database,
  FlaskConical,
  Loader2,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Workflow,
} from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { API_URL, ApiError, apiFetch } from "@/lib/api/client";
import type { Health, PublicStatus } from "@/lib/api/types";
import { cn, formatNumber, formatRelative } from "@/lib/utils";

type StatusResult =
  | { kind: "full"; status: PublicStatus }
  | { kind: "partial"; health: Health };

/**
 * Prefer the aggregate endpoint; fall back to the public /healthz on an API
 * revision that predates it, so the panel is never empty.
 */
async function loadStatus(): Promise<StatusResult> {
  try {
    const status = await apiFetch<PublicStatus>("/api/v1/public/status");
    return { kind: "full", status };
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      return { kind: "partial", health: await apiFetch<Health>("/healthz") };
    }
    throw error;
  }
}

const METRICS = [
  "extraction_accuracy",
  "citation_coverage",
  "verifier_pass_rate",
  "no_legal_advice_rate",
  "priority_agreement",
] as const;

const PRIORITY_TONE: Record<string, string> = {
  critical: "bg-rose-400",
  high: "bg-orange-400",
  medium: "bg-amber-300",
  low: "bg-sky-400",
};

export function StatusPanel() {
  const t = useTranslations("docs.status");
  const query = useQuery({
    queryKey: ["public", "status"],
    queryFn: loadStatus,
    refetchInterval: 60_000,
    retry: 2,
    retryDelay: (attempt) => 4000 * (attempt + 1),
    staleTime: 30_000,
  });
  const [slow, setSlow] = React.useState(false);
  React.useEffect(() => {
    if (!query.isPending) return;
    const timer = setTimeout(() => setSlow(true), 4000);
    return () => clearTimeout(timer);
  }, [query.isPending]);

  if (query.isPending) {
    return (
      <div className="panel flex min-h-[220px] flex-col items-center justify-center gap-2 p-6 text-center" role="status">
        <Loader2 className="size-5 animate-spin text-accent" aria-hidden />
        <p className="text-xs text-muted">{t("loading")}</p>
        {slow ? <p className="text-[11px] text-muted-2">{t("sleeping")}</p> : null}
      </div>
    );
  }

  if (query.isError || !query.data) {
    return (
      <div className="panel flex flex-col items-start gap-3 p-6" role="alert">
        <p className="text-sm text-rose-200">{t("error")}</p>
        <p className="text-[11px] text-muted-2">{t("sleeping")}</p>
        <Button size="sm" variant="secondary" onClick={() => void query.refetch()}>
          <RefreshCw />
          {t("retry")}
        </Button>
      </div>
    );
  }

  if (query.data.kind === "partial") {
    const health = query.data.health;
    return (
      <div className="space-y-3" aria-live="polite">
        <HealthStrip
          ok={health.status === "ok"}
          database={health.database === "ok"}
          revision={health.revision ?? null}
          version={health.version}
          updatedAt={query.dataUpdatedAt}
          endpoint="/healthz"
        />
        <p className="text-[11px] text-amber-200/90">{t("partial")}</p>
        <ModesGrid
          modes={{
            llm_mode: health.llm_mode,
            llm_live_ready: health.llm_live_ready ?? false,
            data_mode: health.data_mode,
            auth_mode: health.auth_mode,
            scheduler_running: health.scheduler_running ?? false,
            scheduler_next_run_at: health.scheduler_next_run_at ?? null,
            live_connectors: health.live_connectors ?? [],
          }}
        />
      </div>
    );
  }

  const status = query.data.status;
  const counts = status.counts;
  return (
    <div className="space-y-3" aria-live="polite">
      <HealthStrip
        ok={status.status === "ok"}
        database={status.database === "ok"}
        revision={status.revision ?? null}
        version={status.version}
        updatedAt={query.dataUpdatedAt}
        cacheSeconds={status.cache_seconds}
        endpoint="/api/v1/public/status"
      />

      <ModesGrid modes={status.modes} />

      {counts ? (
        <section className="panel p-4" aria-labelledby="status-counts">
          <h3 id="status-counts" className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-2">
            <Database className="size-3.5 text-accent/70" aria-hidden />
            {t("countsTitle")}
          </h3>
          <dl className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
            <Metric label={t("counts.signals")} value={counts.signals} hint={`${formatNumber(counts.signals_set_aside)} ${t("counts.setAside")}`} />
            <Metric label={t("counts.evidence")} value={counts.evidence_chunks} />
            <Metric label={t("counts.obligations")} value={counts.obligations} />
            <Metric label={t("counts.openRisks")} value={counts.open_risks} />
            <Metric label={t("counts.verified")} value={counts.verified_risks} />
            <Metric label={t("counts.actions")} value={counts.remediation_actions} />
            <Metric
              label={t("counts.approvalsPending")}
              value={counts.approvals_pending}
              hint={`${formatNumber(counts.approvals_decided)} ${t("counts.approvalsDecided")}`}
            />
            <Metric label={t("counts.reports")} value={counts.reports} />
            <Metric label={t("counts.runs")} value={counts.agent_runs} />
          </dl>
          <PriorityBar byPriority={counts.risks_by_priority} />
        </section>
      ) : null}

      <div className="grid gap-3 lg:grid-cols-3">
        <section className="panel p-4" aria-labelledby="status-eval">
          <h3 id="status-eval" className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-2">
            <FlaskConical className="size-3.5 text-accent/70" aria-hidden />
            {t("evalTitle")}
          </h3>
          {status.evals ? (
            <>
              <p className="mt-3 font-display text-2xl font-semibold text-white">
                {Math.round(status.evals.pass_rate * 100)}%
              </p>
              <p className="text-[11px] text-muted">
                {t("evalPassed", { passed: status.evals.passed_cases, total: status.evals.total_cases })}
                {" · "}
                <span className="font-mono">{status.evals.name}</span>
              </p>
              <ul className="mt-3 space-y-1.5">
                {METRICS.map((metric) => {
                  const value = status.evals![metric];
                  return (
                    <li key={metric}>
                      <div className="flex items-center justify-between text-[10px] text-muted">
                        <span>{t(`metrics.${metric}`)}</span>
                        <span className="font-mono text-slate-300">{value.toFixed(2)}</span>
                      </div>
                      <div className="mt-0.5 h-1 rounded-full bg-white/[0.05]" aria-hidden>
                        <div className="h-1 rounded-full bg-teal-400/80" style={{ width: `${Math.min(100, value * 100)}%` }} />
                      </div>
                    </li>
                  );
                })}
              </ul>
              {status.evals.generated_at ? (
                <p className="mt-2 text-[10px] text-muted-2">{formatRelative(status.evals.generated_at)}</p>
              ) : null}
            </>
          ) : (
            <p className="mt-3 text-xs text-muted">{t("evalNone")}</p>
          )}
        </section>

        <section className="panel p-4" aria-labelledby="status-audit">
          <h3 id="status-audit" className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-2">
            <BadgeCheck className="size-3.5 text-accent/70" aria-hidden />
            {t("auditTitle")}
          </h3>
          {status.audit ? (
            <>
              <p
                className={cn(
                  "mt-3 flex items-center gap-2 text-sm font-medium",
                  status.audit.valid ? "text-emerald-300" : "text-rose-300",
                )}
              >
                {status.audit.valid ? <BadgeCheck className="size-4" aria-hidden /> : <ShieldAlert className="size-4" aria-hidden />}
                {status.audit.valid ? t("auditValid") : t("auditBroken")}
              </p>
              <p className="mt-1 text-[11px] text-muted">{t("auditEvents", { count: status.audit.events })}</p>
              {status.audit.head_prefix ? (
                <p className="mt-1 font-mono text-[10px] text-muted-2">{t("auditHead", { hash: status.audit.head_prefix })}</p>
              ) : null}
              {status.audit.last_event_at ? (
                <p className="mt-1 text-[10px] text-muted-2">
                  {t("auditLast", { time: formatRelative(status.audit.last_event_at) })}
                </p>
              ) : null}
            </>
          ) : null}
        </section>

        <section className="panel p-4" aria-labelledby="status-run">
          <h3 id="status-run" className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-2">
            <Workflow className="size-3.5 text-accent/70" aria-hidden />
            {t("runTitle")}
          </h3>
          {status.last_pipeline_run ? (
            <>
              <p className="mt-3 flex items-center gap-2 text-sm font-medium text-slate-100">
                <span className="capitalize">{status.last_pipeline_run.status}</span>
                {status.last_pipeline_run.mode ? (
                  <span className="rounded border border-border bg-white/[0.03] px-1.5 py-0.5 font-mono text-[9px] uppercase text-muted">
                    {status.last_pipeline_run.mode}
                  </span>
                ) : null}
              </p>
              <p className="mt-1 text-[11px] text-muted">{formatRelative(status.last_pipeline_run.started_at)}</p>
              <p className="mt-1 text-[10px] text-muted-2">
                {t("runCounts", {
                  signals: status.last_pipeline_run.counts?.signals ?? 0,
                  risks: status.last_pipeline_run.counts?.risks ?? 0,
                  setAside: status.last_pipeline_run.counts?.not_applicable ?? 0,
                })}
              </p>
            </>
          ) : (
            <p className="mt-3 text-xs text-muted">{t("runNone")}</p>
          )}
        </section>
      </div>

      {status.sources && status.sources.length > 0 ? (
        <section className="panel p-4" aria-labelledby="status-sources">
          <h3 id="status-sources" className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-2">
            <Activity className="size-3.5 text-accent/70" aria-hidden />
            {t("sourcesTitle")}
          </h3>
          <ul className="mt-3 divide-y divide-border-soft">
            {status.sources.map((source) => (
              <li key={source.stream_key} className="flex flex-wrap items-center justify-between gap-2 py-2 text-[11px]">
                <span className="flex min-w-0 items-center gap-2">
                  <span
                    className={cn(
                      "size-1.5 shrink-0 rounded-full",
                      source.status === "healthy" ? "bg-emerald-400" : "bg-amber-400",
                    )}
                    aria-hidden
                  />
                  <span className="truncate text-slate-200">{source.name}</span>
                  <span className="text-muted-2">{source.jurisdiction}</span>
                </span>
                <span className="flex items-center gap-2 text-muted">
                  <span className="rounded border border-border bg-white/[0.025] px-1.5 py-0.5 font-mono text-[9px] uppercase">
                    {source.last_sync_mode ?? source.connector_key}
                  </span>
                  {source.last_synced_at ? formatRelative(source.last_synced_at) : t("neverSynced")}
                </span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}

function HealthStrip({
  ok,
  database,
  revision,
  version,
  updatedAt,
  cacheSeconds,
  endpoint,
}: {
  ok: boolean;
  database: boolean;
  revision: string | null;
  version: string;
  updatedAt: number;
  cacheSeconds?: number;
  endpoint: string;
}) {
  const t = useTranslations("docs.status");
  return (
    <div className="panel grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
      <div>
        <p className="text-[10px] uppercase tracking-[0.14em] text-muted-2">{t("health")}</p>
        <p className={cn("mt-1 flex items-center gap-2 text-sm font-semibold", ok ? "text-emerald-300" : "text-amber-300")}>
          <span className={cn("size-2 rounded-full live-dot", ok ? "bg-emerald-400" : "bg-amber-400")} aria-hidden />
          {ok ? t("ok") : t("degraded")}
        </p>
        <p className="mt-0.5 text-[10px] text-muted-2">
          {t("database")}: {database ? t("ok") : t("degraded")}
        </p>
      </div>
      <div>
        <p className="text-[10px] uppercase tracking-[0.14em] text-muted-2">{t("revision")}</p>
        <p className="mt-1 font-mono text-sm text-slate-100">{revision ?? t("unknownRevision")}</p>
        <p className="mt-0.5 text-[10px] text-muted-2">
          {t("version")} {version}
        </p>
      </div>
      <div className="sm:col-span-2">
        <p className="text-[10px] uppercase tracking-[0.14em] text-muted-2">{t("endpoint")}</p>
        <a
          href={`${API_URL}${endpoint}`}
          target="_blank"
          rel="noreferrer"
          className="mt-1 block break-all font-mono text-[11px] text-teal-200 underline-offset-2 hover:underline"
        >
          {API_URL.replace(/^https?:\/\//, "")}
          {endpoint}
        </a>
        <p className="mt-0.5 text-[10px] text-muted-2">
          {t("updated", { time: formatRelative(new Date(updatedAt)) })}
          {cacheSeconds ? ` · ${t("cached", { seconds: cacheSeconds })}` : null}
        </p>
      </div>
    </div>
  );
}

type ModesInput = {
  llm_mode: string;
  llm_live_ready: boolean;
  data_mode: string;
  auth_mode: string;
  scheduler_running: boolean;
  scheduler_next_run_at?: string | null;
  live_connectors: string[];
  embedding_mode?: string;
  rag_contextual_mode?: string;
  storage_backend?: string;
};

function ModesGrid({ modes }: { modes: ModesInput }) {
  const t = useTranslations("docs.status");
  const items: Array<{ label: string; value: string; hint?: string }> = [
    {
      label: t("modes.llm"),
      value: modes.llm_mode,
      hint: modes.llm_live_ready ? t("modes.llmReady") : t("modes.llmNotReady"),
    },
    { label: t("modes.data"), value: modes.data_mode, hint: modes.live_connectors.join(", ") },
  ];
  if (modes.embedding_mode) items.push({ label: t("modes.embedding"), value: modes.embedding_mode });
  if (modes.rag_contextual_mode) items.push({ label: t("modes.contextual"), value: modes.rag_contextual_mode });
  items.push({ label: t("modes.auth"), value: modes.auth_mode });
  if (modes.storage_backend) items.push({ label: t("modes.storage"), value: modes.storage_backend });
  items.push({
    label: t("modes.scheduler"),
    value: modes.scheduler_running ? t("modes.schedulerOn") : t("modes.schedulerOff"),
    hint: modes.scheduler_next_run_at
      ? t("modes.nextRun", { time: formatRelative(modes.scheduler_next_run_at) })
      : undefined,
  });

  return (
    <section className="panel p-4" aria-labelledby="status-modes">
      <h3 id="status-modes" className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-2">
        <Sparkles className="size-3.5 text-accent/70" aria-hidden />
        {t("modesTitle")}
      </h3>
      <dl className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-7">
        {items.map((item) => (
          <div key={item.label} className="rounded-lg border border-border-soft bg-white/[0.018] px-2.5 py-2">
            <dt className="text-[9px] uppercase tracking-[0.12em] text-muted-2">{item.label}</dt>
            <dd className="mt-1 font-mono text-xs text-slate-100">{item.value}</dd>
            {item.hint ? <dd className="mt-0.5 text-[9px] leading-snug text-muted-2">{item.hint}</dd> : null}
          </div>
        ))}
      </dl>
    </section>
  );
}

function Metric({ label, value, hint }: { label: string; value: number; hint?: string }) {
  return (
    <div className="rounded-lg border border-border-soft bg-white/[0.018] px-2.5 py-2">
      <dt className="text-[9px] uppercase tracking-[0.12em] text-muted-2">{label}</dt>
      <dd className="mt-1 font-display text-xl font-semibold tracking-tight text-white">{formatNumber(value)}</dd>
      {hint ? <dd className="text-[9px] text-muted-2">{hint}</dd> : null}
    </div>
  );
}

function PriorityBar({ byPriority }: { byPriority: Record<string, number> }) {
  const t = useTranslations("docs.status");
  const order = ["critical", "high", "medium", "low"] as const;
  const total = order.reduce((sum, key) => sum + (byPriority[key] ?? 0), 0);
  if (!total) return null;
  return (
    <div className="mt-3">
      <div className="flex h-2 overflow-hidden rounded-full bg-white/[0.04]" aria-hidden>
        {order.map((key) =>
          byPriority[key] ? (
            <div key={key} className={PRIORITY_TONE[key]} style={{ width: `${(byPriority[key] / total) * 100}%` }} />
          ) : null,
        )}
      </div>
      <ul className="mt-2 flex flex-wrap gap-3 text-[10px] text-muted">
        {order.map((key) => (
          <li key={key} className="flex items-center gap-1.5">
            <span className={cn("size-1.5 rounded-full", PRIORITY_TONE[key])} aria-hidden />
            {t(`priority.${key}`)} <span className="font-mono text-slate-300">{byPriority[key] ?? 0}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
