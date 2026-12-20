"use client";

import {
  ArrowRight,
  Check,
  Clock3,
  Database,
  Filter,
  Gauge,
  Loader2,
  Lock,
  Minus,
  Radio,
  RefreshCw,
  ScanSearch,
  ShieldCheck,
  Sparkles,
  Waypoints,
  Wrench,
  X,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { StatusBadge } from "@/components/common/badges";
import { SectionHeading } from "@/components/common/page-header";
import { Button } from "@/components/ui/button";
import type { LiveRunState, NodeStatus, PipelineNode } from "@/lib/api/pipeline-stream";
import type { AgentRun, DashboardSummary } from "@/lib/api/types";
import { cn, formatPercent, formatRelative, shortHash } from "@/lib/utils";

type PipelinePanelProps = {
  summary: DashboardSummary;
  latestRun?: AgentRun;
  canRun: boolean;
  running: boolean;
  onRun: (mode: "mock" | "live") => void;
  live?: LiveRunState;
};

type StripNode = Exclude<PipelineNode, "persist">;

const STRIP: Array<{ node: StripNode; icon: React.ComponentType<{ className?: string }> }> = [
  { node: "ingest", icon: Database },
  { node: "triage", icon: Filter },
  { node: "extract", icon: ScanSearch },
  { node: "map", icon: Waypoints },
  { node: "score", icon: Gauge },
  { node: "remediate", icon: Wrench },
  { node: "verify", icon: ShieldCheck },
  { node: "repair", icon: RefreshCw },
];

const num = (value: unknown): number | null => (typeof value === "number" ? value : null);

export function PipelinePanel({
  summary,
  latestRun,
  canRun,
  running,
  onRun,
  live,
}: PipelinePanelProps) {
  const t = useTranslations("dashboard");
  const lt = useTranslations("pipelineLive");
  const output = (latestRun?.output ?? {}) as Record<string, unknown>;
  const counts = (output.counts && typeof output.counts === "object" ? output.counts : {}) as Record<
    string,
    number
  >;
  const verification = Array.isArray(output.verification)
    ? output.verification.filter(
        (item) => typeof item === "object" && item !== null && item.status === "verified",
      ).length
    : null;
  const hasRun = Boolean(latestRun);
  const repairs = typeof output.repair_attempts === "number" ? output.repair_attempts : null;

  const liveActive = Boolean(live && live.status !== "idle");
  const labels: Record<PipelineNode, string> = {
    ingest: t("stepIngest"),
    triage: lt("triage"),
    extract: t("stepExtract"),
    map: t("stepMap"),
    score: t("stepScore"),
    remediate: t("stepRemediate"),
    verify: t("stepVerify"),
    repair: t("stepRepair"),
    persist: lt("persist"),
  };
  const label = (node: PipelineNode) => labels[node];

  // Static view: the last stored run (or workspace totals before any run).
  const staticValue = (node: StripNode): { value: string | number; unit: string } => {
    switch (node) {
      case "ingest":
        return {
          value: hasRun ? (counts.signals ?? 0) : summary.signals_last_7_days,
          unit: lt("unitSignals"),
        };
      case "triage":
        return {
          value: hasRun ? (counts.not_applicable ?? 0) : "—",
          unit: lt("unitSetAside"),
        };
      case "extract":
        return { value: hasRun ? (counts.candidate_signals ?? 0) : "—", unit: lt("unitCandidates") };
      case "map":
        return { value: hasRun ? (counts.obligations ?? 0) : "—", unit: lt("unitObligations") };
      case "score":
        return {
          value: hasRun ? (counts.risks ?? 0) : summary.total_risks,
          unit: hasRun ? lt("unitNewRisks") : lt("unitInRegister"),
        };
      case "remediate":
        return { value: hasRun ? (counts.actions ?? 0) : "—", unit: lt("unitActions") };
      case "verify":
        return verification != null
          ? { value: verification, unit: lt("unitVerified") }
          : { value: formatPercent(summary.verified_evidence_rate, 0), unit: lt("unitEvidenceRate") };
      case "repair":
        return { value: hasRun ? (repairs ?? 0) : "—", unit: lt("unitRepairs") };
    }
  };

  // Live view: numbers from the node_finished events of the current run.
  const liveValue = (node: StripNode): { value: string | number; unit: string } => {
    const progress = live!.nodes[node];
    const data = progress.data;
    if (progress.status === "active") return { value: "…", unit: lt("unitRunning") };
    if (progress.status === "skipped") return { value: "—", unit: lt("unitSkipped") };
    if (progress.status === "pending") return { value: "—", unit: lt("unitWaiting") };
    switch (node) {
      case "ingest":
        return { value: num(data.signals) ?? 0, unit: lt("unitSignals") };
      case "triage":
        return { value: num(data.set_aside) ?? 0, unit: lt("unitSetAside") };
      case "extract":
        return { value: num(data.obligations) ?? 0, unit: lt("unitObligations") };
      case "map":
      case "score":
        return { value: num(data.risks) ?? 0, unit: lt("unitRisks") };
      case "remediate":
        return { value: num(data.actions) ?? 0, unit: lt("unitActions") };
      case "verify": {
        const statuses = (data.statuses ?? {}) as Record<string, number>;
        return { value: statuses.verified ?? 0, unit: lt("unitVerified") };
      }
      case "repair":
        return { value: num(data.attempt) ?? progress.attempts, unit: lt("unitRepairs") };
    }
  };

  const nodeStatus = (node: StripNode): NodeStatus =>
    liveActive ? live!.nodes[node].status : hasRun ? "done" : "pending";

  const staticMessage =
    typeof output.message === "string"
      ? output.message
      : latestRun?.status === "failed"
        ? latestRun.error
        : t("noRuns");

  const liveMessage = (() => {
    if (!live || !liveActive) return null;
    if (live.status === "starting") return lt("statusStarting");
    if (live.status === "done" || live.status === "failed") {
      return live.message ?? (live.status === "done" ? lt("statusDone") : lt("statusFailed"));
    }
    if (live.activeNode) return lt("activeStage", { stage: label(live.activeNode) });
    return live.status === "polling" ? lt("statusPolling") : lt("statusStreaming");
  })();

  const liveBadge =
    live && liveActive
      ? live.status === "streaming"
        ? lt("badgeStreaming")
        : live.status === "polling"
          ? lt("badgePolling")
          : live.status === "starting"
            ? lt("badgeStarting")
            : live.status === "done"
              ? lt("badgeDone")
              : lt("badgeFailed")
      : null;

  return (
    <div className="panel relative overflow-hidden p-5" data-testid="agent-activity">
      <div className="pointer-events-none absolute inset-x-0 top-0 h-20 bg-gradient-to-b from-teal-400/[0.045] to-transparent" />
      <div className="relative">
        <SectionHeading
          title={t("agentActivity")}
          description={lt("subtitle")}
          action={
            <div className="flex items-center gap-2">
              {liveBadge ? (
                <span
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-medium",
                    live?.status === "failed"
                      ? "border-rose-400/25 bg-rose-400/10 text-rose-200"
                      : live?.status === "done"
                        ? "border-emerald-400/25 bg-emerald-400/10 text-emerald-200"
                        : "border-teal-400/25 bg-teal-400/10 text-teal-200",
                  )}
                >
                  {running ? <Radio className="size-3 live-dot" /> : null}
                  {liveBadge}
                </span>
              ) : latestRun ? (
                <StatusBadge status={latestRun.status} />
              ) : null}
              <Button
                size="sm"
                variant="secondary"
                onClick={() => onRun("mock")}
                loading={running}
                disabled={!canRun || running}
                title={canRun ? lt("runTitle") : lt("lockedTitle")}
              >
                {!canRun ? <Lock /> : <Sparkles />}
                {running ? t("running") : t("runPipeline")}
              </Button>
            </div>
          }
        />

        <ol
          className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-8"
          aria-label={lt("stripLabel")}
        >
          {STRIP.map((step, index) => {
            const Icon = step.icon;
            const status = nodeStatus(step.node);
            const { value, unit } = liveActive ? liveValue(step.node) : staticValue(step.node);
            const active = status === "active";
            return (
              <li
                key={step.node}
                data-node={step.node}
                data-status={status}
                aria-current={active ? "step" : undefined}
                className={cn(
                  "relative rounded-lg border p-2.5 transition-all duration-300",
                  active
                    ? "border-accent/50 bg-accent/[0.07] shadow-[0_0_24px_-10px_rgba(45,212,191,0.8)]"
                    : status === "failed"
                      ? "border-rose-400/40 bg-rose-400/[0.05]"
                      : "border-border-soft bg-white/[0.018] hover:border-accent/20 hover:bg-white/[0.03]",
                  status === "skipped" && "opacity-60",
                )}
              >
                {active ? (
                  <span className="pointer-events-none absolute inset-x-0 bottom-0 h-0.5 overflow-hidden rounded-b-lg">
                    <span className="block h-full w-1/2 animate-[scan_1.2s_linear_infinite] bg-gradient-to-r from-transparent via-accent to-transparent motion-reduce:animate-none" />
                  </span>
                ) : null}
                <div className="flex items-center gap-1.5 text-[9px] font-semibold uppercase tracking-[0.1em] text-muted-2">
                  <Icon className={cn("size-3", active ? "text-accent" : "text-accent/70")} />
                  {label(step.node)}
                </div>
                <p className="mt-1.5 font-display text-xl font-semibold tracking-tight text-slate-100">
                  {value}
                </p>
                <p className="text-[8px] uppercase tracking-wider text-muted-2/80">{unit}</p>
                <div className="absolute right-2 top-2" aria-hidden>
                  <StepIcon status={status} />
                </div>
                <span className="sr-only">{lt(`status_${status}`)}</span>
                {index < STRIP.length - 1 ? (
                  <ArrowRight className="absolute -right-2.5 top-1/2 hidden size-3 -translate-y-1/2 text-border xl:block" />
                ) : null}
              </li>
            );
          })}
        </ol>

        <div className="mt-4 flex flex-col gap-1.5 border-t border-border-soft pt-3 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-[10px] leading-relaxed text-muted" role="status" aria-live="polite">
            {liveMessage ?? staticMessage ?? t("noRuns")}
            {live && liveActive && live.setAside ? (
              <span className="ml-1.5 text-amber-200/90">
                · {lt("setAside", { count: live.setAside })}
              </span>
            ) : null}
            {live && liveActive && live.errorCount > 0 ? (
              <span className="ml-1.5 text-rose-200/90">
                · {lt("reviewItems", { count: live.errorCount })}
              </span>
            ) : null}
          </p>
          {live && liveActive && live.runId ? (
            <div className="flex flex-wrap items-center gap-2 text-[9px] text-muted-2">
              {live.nodes.persist.status !== "pending" ? (
                <span>
                  {lt("persist")}: {lt(`status_${live.nodes.persist.status}`)}
                </span>
              ) : null}
              <span className="font-mono">{shortHash(live.runId, 13)}</span>
              {live.mode ? (
                <span className="rounded border border-border bg-white/[0.025] px-1.5 py-0.5 font-mono uppercase">
                  {live.mode}
                </span>
              ) : null}
              <span className="rounded border border-teal-400/20 bg-teal-400/[0.06] px-1.5 py-0.5 font-mono uppercase text-teal-200/80">
                SSE
              </span>
            </div>
          ) : latestRun ? (
            <div className="flex flex-wrap items-center gap-2 text-[9px] text-muted-2">
              <span>
                {t("lastRun")} {formatRelative(latestRun.started_at)}
              </span>
              <span className="text-muted-2/60">·</span>
              <span className="font-mono">{shortHash(latestRun.trace_id, 18)}</span>
              <span className="rounded border border-border bg-white/[0.025] px-1.5 py-0.5 font-mono uppercase">
                {String(output.mode ?? "mock")}
              </span>
            </div>
          ) : (
            <span className="text-[9px] text-muted-2">{lt("footerStatic")}</span>
          )}
        </div>
      </div>
    </div>
  );
}

function StepIcon({ status }: { status: NodeStatus }) {
  if (status === "active") {
    return (
      <span className="flex size-3.5 items-center justify-center rounded-full bg-accent/15 text-accent">
        <Loader2 className="size-2.5 animate-spin motion-reduce:animate-none" />
      </span>
    );
  }
  if (status === "done") {
    return (
      <span className="flex size-3.5 items-center justify-center rounded-full bg-emerald-400/15 text-emerald-300">
        <Check className="size-2.5" />
      </span>
    );
  }
  if (status === "failed") {
    return (
      <span className="flex size-3.5 items-center justify-center rounded-full bg-rose-400/15 text-rose-300">
        <X className="size-2.5" />
      </span>
    );
  }
  if (status === "skipped") {
    return (
      <span className="flex size-3.5 items-center justify-center rounded-full bg-white/[0.04] text-muted-2">
        <Minus className="size-2.5" />
      </span>
    );
  }
  return (
    <span className="flex size-3.5 items-center justify-center rounded-full bg-white/[0.04] text-muted-2">
      <Clock3 className="size-2.5" />
    </span>
  );
}
