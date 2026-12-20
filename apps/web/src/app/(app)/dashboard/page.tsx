"use client";

import {
  ChevronDown,
  FileText,
  ListChecks,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import * as React from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/common/page-header";
import { ErrorState, InlineLoading, PageSkeleton } from "@/components/common/states";
import { StatCard } from "@/components/common/stat-card";
import { ExposureTreemap } from "@/components/dashboard/exposure-treemap";
import { LatestSignals } from "@/components/dashboard/latest-signals";
import { PipelinePanel } from "@/components/dashboard/pipeline-panel";
import { PriorityQueue } from "@/components/dashboard/priority-queue";
import { SourceHealthPanel } from "@/components/dashboard/source-health";
import { RiskHeatmap } from "@/components/dashboard/risk-heatmap";
import { RiskTrendChart } from "@/components/dashboard/trend-chart";
import { WarehouseInsightsCard } from "@/components/dashboard/warehouse-insights";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  useDashboard,
  useMeta,
  usePipelineRuns,
  useWarehouseInsights,
} from "@/lib/api/hooks";
import { useErrorMessage } from "@/lib/api/use-error-message";
import { useLivePipelineRun, type LiveRunOutcome } from "@/lib/api/use-live-pipeline";
import { useAuthStore, usePermissions } from "@/lib/auth/store";
import { formatDate, formatPercent } from "@/lib/utils";

/** Greeting for the viewer's local time of day (the page renders client-side). */
function greetingKey() {
  const hour = new Date().getHours();
  if (hour >= 5 && hour < 12) return "greetingMorning" as const;
  if (hour >= 12 && hour < 18) return "greetingAfternoon" as const;
  return "greetingEvening" as const;
}

export default function DashboardPage() {
  const errorMessage = useErrorMessage();
  const t = useTranslations("dashboard");
  const common = useTranslations("common");
  const nav = useTranslations("nav");
  const user = useAuthStore((state) => state.user);
  const { canAnalyze } = usePermissions();
  const dashboard = useDashboard();
  const meta = useMeta();
  const lt = useTranslations("pipelineLive");
  const runs = usePipelineRuns(canAnalyze);
  const insights = useWarehouseInsights();
  const onFinished = React.useCallback(
    (outcome: LiveRunOutcome) => {
      const notify = outcome.status === "failed" ? toast.error : toast.success;
      notify(outcome.message ?? (outcome.status === "failed" ? lt("statusFailed") : lt("statusDone")), {
        description:
          outcome.errorCount > 0
            ? lt("reviewItems", { count: outcome.errorCount })
            : outcome.traceId
              ? t("traceId", { id: outcome.traceId.slice(0, 16) })
              : undefined,
      });
    },
    [lt, t],
  );
  const livePipeline = useLivePipelineRun(onFinished);

  if (dashboard.isLoading) return <PageSkeleton />;
  if (dashboard.isError) {
    return (
      <ErrorState
        error={dashboard.error}
        onRetry={() => void dashboard.refetch()}
      />
    );
  }
  if (!dashboard.data) return <PageSkeleton />;

  const summary = dashboard.data;
  const latestRun = runs.data?.[0];
  const firstName = user?.name?.split(" ")[0] ?? t("there");
  const company = meta.data?.company.name ?? summary.company_name;

  const run = (mode: "mock" | "live") => {
    livePipeline.start(mode).catch((error: unknown) => {
      toast.error(lt("statusFailed"), {
        description: errorMessage(error),
      });
    });
  };

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow={`${nav("overview")} · ${company}`}
        title={t(greetingKey(), { name: firstName })}
        description={t("subtitle")}
      >
        <Button variant="secondary" asChild>
          <Link href="/reports">
            <FileText />
            {nav("reports")}
          </Link>
        </Button>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              loading={livePipeline.running}
              disabled={!canAnalyze || livePipeline.running}
              title={
                canAnalyze
                  ? t("runPipelineTitle")
                  : common("analystRequired")
              }
            >
              <Sparkles />
              {livePipeline.running ? t("running") : t("runPipeline")}
              <ChevronDown className="size-3.5 opacity-70" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuLabel>{t("agentExecution")}</DropdownMenuLabel>
            <DropdownMenuItem onSelect={() => run("mock")} disabled={!canAnalyze}>
              <Sparkles />
              {t("runMock")}
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => run("live")} disabled={!canAnalyze}>
              <Sparkles />
              {t("runLive")}
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <div className="px-2 py-1.5 text-[10px] leading-relaxed text-muted-2">
              {t("liveModeHint")}
            </div>
          </DropdownMenuContent>
        </DropdownMenu>
      </PageHeader>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          label={t("openRisks")}
          value={summary.open_risks}
          hint={t("hintTotals", { total: summary.total_risks, critical: summary.critical_risks })}
          icon={ShieldAlert}
          tone="sky"
          trend={summary.trend.map((point) => point.open)}
        />
        <StatCard
          label={t("critical")}
          value={summary.critical_risks}
          hint={t("hintHigh", { count: summary.high_risks })}
          icon={ShieldAlert}
          tone="rose"
          trend={summary.trend.map((point) => point.high)}
        />
        <StatCard
          label={t("pendingApprovals")}
          value={summary.pending_approvals}
          hint={t("hintApprovals")}
          icon={ListChecks}
          tone="amber"
        />
        <StatCard
          label={t("verifiedEvidence")}
          value={formatPercent(summary.verified_evidence_rate, 0)}
          hint={t("hintEvidence")}
          icon={ShieldCheck}
          tone="teal"
        />
      </div>

      <PipelinePanel
        summary={summary}
        latestRun={latestRun}
        canRun={canAnalyze}
        running={livePipeline.running}
        onRun={run}
        live={livePipeline.state}
      />

      <div className="grid gap-4 xl:grid-cols-12">
        <div className="panel p-5 xl:col-span-8">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
            <div>
              <h2 className="font-display text-sm font-semibold tracking-tight text-slate-100">
                {t("riskTrend")}
              </h2>
              <p className="mt-0.5 text-[11px] text-muted">{t("riskTrendSub")}</p>
            </div>
            <div className="flex items-center gap-4 text-[10px] text-muted">
              <span className="flex items-center gap-1.5">
                <span className="size-1.5 rounded-full bg-teal-400" />
                {t("legendOpen")}
              </span>
              <span className="flex items-center gap-1.5">
                <span className="size-1.5 rounded-full bg-rose-400" />
                {t("legendHighCritical")}
              </span>
              <span className="hidden items-center gap-1.5 text-muted-2 sm:flex">
                {formatDate(new Date(), "dd MMM yyyy")}
              </span>
            </div>
          </div>
          <RiskTrendChart summary={summary} />
        </div>
        <div className="xl:col-span-4">
          <PriorityQueue risks={summary.top_risks} />
        </div>
      </div>

      {insights.data ? (
        <>
          <div className="grid gap-4 xl:grid-cols-12">
            <div className="xl:col-span-5">
              <RiskHeatmap cells={insights.data.heatmap} />
            </div>
            <div className="xl:col-span-7">
              <WarehouseInsightsCard insights={insights.data} />
            </div>
          </div>
          <ExposureTreemap shares={insights.data.concentration.shares} />
        </>
      ) : insights.isError ? (
        <ErrorState error={insights.error} onRetry={() => void insights.refetch()} />
      ) : (
        <div className="panel p-5">
          <InlineLoading />
        </div>
      )}

      <div className="grid gap-4 xl:grid-cols-12">
        <div className="xl:col-span-5">
          <SourceHealthPanel sources={summary.source_health} />
        </div>
        <div className="xl:col-span-7">
          <LatestSignals signals={summary.recent_signals} />
        </div>
      </div>

      <p className="px-1 text-[10px] leading-relaxed text-muted-2">
        {common("notLegalAdvice")} {t("footerNote")}
      </p>
    </div>
  );
}
