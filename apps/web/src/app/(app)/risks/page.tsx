"use client";

import {
  ArrowUpRight,
  FileSearch,
  FilterX,
  ListChecks,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  X,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import * as React from "react";

import {
  PriorityBadge,
  StatusBadge,
  VerificationBadge,
} from "@/components/common/badges";
import { PageHeader } from "@/components/common/page-header";
import { ScorePill } from "@/components/common/score-ring";
import { EmptyState, ErrorState, PageSkeleton } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useRisks, useSuppliers } from "@/lib/api/hooks";
import type { RiskFilters, RiskListItem } from "@/lib/api/types";
import { useEnumLabel } from "@/lib/labels";
import { cn, formatRelative } from "@/lib/utils";

const priorityOrder = ["critical", "high", "medium", "low"] as const;

function RiskTableRow({ risk }: { risk: RiskListItem }) {
  const t = useTranslations("risks");
  const common = useTranslations("common");
  const label = useEnumLabel();
  const router = useRouter();
  return (
    // The whole row is clickable with a mouse; keyboard and screen-reader
    // users get a real link on the title.
    <TableRow
      className="group cursor-pointer border-border-soft/60"
      onClick={() => router.push(`/risks/${risk.id}`)}
    >
      <TableCell className="py-3.5">
        <div className="max-w-[440px]">
          <Link
            href={`/risks/${risk.id}`}
            onClick={(event) => event.stopPropagation()}
            className="line-clamp-1 rounded-sm text-[13px] font-medium text-slate-200 outline-none transition-colors group-hover:text-white focus-visible:ring-2 focus-visible:ring-accent/60"
          >
            {risk.title}
          </Link>
          <p className="mt-1 line-clamp-1 text-[10px] text-muted-2">
            {risk.obligation_title ?? label("category", risk.category)} ·{" "}
            {formatRelative(risk.created_at)}
          </p>
        </div>
      </TableCell>
      <TableCell className="hidden xl:table-cell">
        <div className="flex items-center gap-2">
          <div className="flex size-6 items-center justify-center rounded-md border border-border bg-white/[0.025] text-[9px] font-semibold text-muted">
            {risk.supplier_name?.slice(0, 2).toUpperCase() ?? "CO"}
          </div>
          <span className="max-w-[150px] truncate text-[11px] text-slate-300">
            {risk.supplier_name ?? common("companyLevel")}
          </span>
        </div>
      </TableCell>
      <TableCell>
        <ScorePill score={risk.score} priority={risk.priority} />
      </TableCell>
      <TableCell>
        <PriorityBadge priority={risk.priority} />
      </TableCell>
      <TableCell className="hidden lg:table-cell">
        <VerificationBadge status={risk.verification_status} />
      </TableCell>
      <TableCell className="hidden md:table-cell">
        <StatusBadge status={risk.status} />
      </TableCell>
      <TableCell className="hidden sm:table-cell">
        <div className="flex items-center gap-3 text-[10px] text-muted-2">
          <span className="flex items-center gap-1" title={t("evidenceItems", { count: risk.evidence_count })}>
            <FileSearch className="size-3" />
            {risk.evidence_count}
          </span>
          <span className="flex items-center gap-1" title={t("actionItems", { count: risk.action_count })}>
            <ListChecks className="size-3" />
            {risk.action_count}
          </span>
        </div>
      </TableCell>
      <TableCell className="w-8">
        <ArrowUpRight className="size-3.5 text-muted-2 opacity-0 transition-all group-hover:translate-x-0.5 group-hover:opacity-100 group-hover:text-accent" />
      </TableCell>
    </TableRow>
  );
}

function RiskMobileCard({ risk }: { risk: RiskListItem }) {
  const common = useTranslations("common");
  return (
    <Link
      href={`/risks/${risk.id}`}
      className="block rounded-xl border border-border bg-[#0a1322] p-4 transition-colors hover:border-accent/25"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="mb-2 flex flex-wrap items-center gap-1.5">
            <PriorityBadge priority={risk.priority} />
            <VerificationBadge status={risk.verification_status} />
            <StatusBadge status={risk.status} />
          </div>
          <p className="text-sm font-medium leading-snug text-slate-100">{risk.title}</p>
        </div>
        <ScorePill score={risk.score} priority={risk.priority} />
      </div>
      <p className="mt-2 line-clamp-2 text-[11px] leading-relaxed text-muted">{risk.description}</p>
      <div className="mt-3 flex items-center justify-between border-t border-border-soft pt-2.5">
        <span className="text-[10px] text-muted-2">{risk.supplier_name ?? common("companyLevel")}</span>
        <span className="flex items-center gap-1 text-[9px] text-muted-2">
          <FileSearch className="size-3" /> {risk.evidence_count}
          <span className="mx-1">·</span>
          <ListChecks className="size-3" /> {risk.action_count}
        </span>
      </div>
    </Link>
  );
}

export default function RisksPage() {
  // useSearchParams needs a Suspense boundary for the static build.
  return (
    <React.Suspense fallback={<PageSkeleton cards={0} />}>
      <RisksView />
    </React.Suspense>
  );
}

const SEVERITY_VALUES = ["critical", "high", "medium", "low"];
const LIKELIHOOD_VALUES = ["rare", "unlikely", "possible", "likely"];

function RisksView() {
  const t = useTranslations("risks");
  const ti = useTranslations("insights");
  const common = useTranslations("common");
  const nav = useTranslations("nav");
  const label = useEnumLabel();
  const router = useRouter();
  const params = useSearchParams();
  // Heat-map and treemap deep links: /risks?severity=high&likelihood=possible, /risks?supplier=<id>
  const severityParam = params.get("severity");
  const likelihoodParam = params.get("likelihood");
  const severity =
    severityParam && SEVERITY_VALUES.includes(severityParam) ? severityParam : undefined;
  const likelihood =
    likelihoodParam && LIKELIHOOD_VALUES.includes(likelihoodParam) ? likelihoodParam : undefined;
  const [search, setSearch] = React.useState("");
  const deferredSearch = React.useDeferredValue(search);
  const [priority, setPriority] = React.useState("all");
  const [status, setStatus] = React.useState("all");
  const [verification, setVerification] = React.useState("all");
  const [supplier, setSupplier] = React.useState(params.get("supplier") ?? "all");
  const [sort, setSort] = React.useState("score");
  const suppliers = useSuppliers();

  const filters: RiskFilters = {
    q: deferredSearch.trim() || undefined,
    priority: priority === "all" ? undefined : priority,
    status: status === "all" ? undefined : status,
    verification_status: verification === "all" ? undefined : verification,
    supplier_id: supplier === "all" ? undefined : supplier,
    severity,
    likelihood,
    sort,
    limit: 100,
  };
  const risks = useRisks(filters);

  const reset = () => {
    setSearch("");
    setPriority("all");
    setStatus("all");
    setVerification("all");
    setSupplier("all");
    setSort("score");
    if (params.toString()) router.replace("/risks");
  };

  const clearCell = () => {
    const next = new URLSearchParams(params.toString());
    next.delete("severity");
    next.delete("likelihood");
    const query = next.toString();
    router.replace(query ? `/risks?${query}` : "/risks");
  };

  const activeFilterCount = [
    priority !== "all",
    status !== "all",
    verification !== "all",
    supplier !== "all",
    search.trim().length > 0,
    Boolean(severity || likelihood),
  ].filter(Boolean).length;

  // counts_by_priority covers the whole register (it ignores filters), so the
  // "All risks" chip sums it too; risks.data.total is the filtered count.
  const counts = risks.data?.counts_by_priority ?? {};
  const allRisksTotal = priorityOrder.reduce((sum, item) => sum + (counts[item] ?? 0), 0);

  return (
    <div className="space-y-5">
      <PageHeader eyebrow={`${nav("act")} · ${nav("risks")}`} title={t("title")} description={t("subtitle")}>
        <Button variant="secondary" asChild>
          <Link href="/graph">
            <SlidersHorizontal />
            {nav("graph")}
          </Link>
        </Button>
        <Button asChild>
          <Link href="/approvals">
            <ShieldCheck />
            {nav("approvals")}
          </Link>
        </Button>
      </PageHeader>

      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => setPriority("all")}
          className={cn(
            "flex h-8 items-center gap-2 rounded-lg border px-3 text-[11px] font-medium transition-colors",
            priority === "all"
              ? "border-accent/30 bg-accent/10 text-teal-200"
              : "border-border bg-white/[0.02] text-muted hover:border-accent/20 hover:text-slate-200",
          )}
        >
          {t("allRisks")}
          <span className="font-mono text-[10px] opacity-70">{allRisksTotal}</span>
        </button>
        {priorityOrder.map((item) => {
          const count = counts[item] ?? 0;
          return (
            <button
              key={item}
              type="button"
              onClick={() => setPriority(item)}
              className={cn(
                "flex h-8 items-center gap-2 rounded-lg border px-3 text-[11px] font-medium transition-colors",
                priority === item
                  ? "border-accent/30 bg-accent/10 text-teal-200"
                  : "border-border bg-white/[0.02] text-muted hover:border-accent/20 hover:text-slate-200",
              )}
            >
              <span
                className={cn(
                  "size-1.5 rounded-full",
                  item === "critical"
                    ? "bg-rose-400"
                    : item === "high"
                      ? "bg-orange-400"
                      : item === "medium"
                        ? "bg-amber-400"
                        : "bg-slate-400",
                )}
              />
              {label("priority", item)}
              <span className="font-mono text-[10px] opacity-70">{count}</span>
            </button>
          );
        })}
        {severity || likelihood ? (
          <span className="flex h-8 items-center gap-2 rounded-lg border border-accent/30 bg-accent/10 pl-3 pr-1 text-[11px] font-medium text-teal-200">
            {ti("filteredBy", {
              severity: severity ? ti(`severity_${severity}`) : "—",
              likelihood: likelihood ? ti(`likelihood_${likelihood}`) : "—",
            })}
            <button
              type="button"
              onClick={clearCell}
              aria-label={ti("clearCell")}
              title={ti("clearCell")}
              className="flex size-6 items-center justify-center rounded-md hover:bg-accent/15"
            >
              <X className="size-3.5" />
            </button>
          </span>
        ) : null}
        <span className="ml-auto hidden text-[10px] text-muted-2 sm:block">
          {t("newNote")}
        </span>
      </div>

      <div className="panel p-3">
        <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-[minmax(200px,1.4fr)_repeat(4,minmax(130px,0.7fr))_auto]">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-2" />
            <Input
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder={t("searchPlaceholder")}
              aria-label={t("searchPlaceholder")}
              className="pl-8"
            />
          </div>
          <Select value={priority} onValueChange={setPriority}>
            <SelectTrigger>
              <SelectValue placeholder={common("priority")} />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{t("allPriorities")}</SelectItem>
              {priorityOrder.map((item) => (
                <SelectItem key={item} value={item}>
                  {label("priority", item)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={status} onValueChange={setStatus}>
            <SelectTrigger>
              <SelectValue placeholder={common("status")} />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{t("allStatuses")}</SelectItem>
              {["open", "in_review", "mitigating", "closed"].map((item) => (
                <SelectItem key={item} value={item}>
                  {label("status", item)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={verification} onValueChange={setVerification}>
            <SelectTrigger>
              <SelectValue placeholder={t("verification")} />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{t("allVerification")}</SelectItem>
              <SelectItem value="verified">{common("verified")}</SelectItem>
              <SelectItem value="needs_review">{common("needsReview")}</SelectItem>
              <SelectItem value="insufficient_evidence">{common("insufficient")}</SelectItem>
            </SelectContent>
          </Select>
          <Select value={supplier} onValueChange={setSupplier}>
            <SelectTrigger>
              <SelectValue placeholder={common("supplier")} />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{t("allSuppliers")}</SelectItem>
              {(suppliers.data ?? []).map((item) => (
                <SelectItem key={item.id} value={item.id}>
                  {item.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <div className="flex gap-2">
            <Select value={sort} onValueChange={setSort}>
              <SelectTrigger className="min-w-[130px]">
                <SelectValue placeholder={t("sort")} />
              </SelectTrigger>
              <SelectContent>
                {["score", "created_at", "updated_at", "priority"].map((item) => (
                  <SelectItem key={item} value={item}>
                    {label("sort", item)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Button
              variant="ghost"
              size="icon"
              onClick={reset}
              disabled={activeFilterCount === 0}
              title={common("clearFilters")}
              aria-label={common("clearFilters")}
            >
              <FilterX />
            </Button>
          </div>
        </div>
        {activeFilterCount > 0 ? (
          <div className="mt-2 flex items-center gap-2 border-t border-border-soft pt-2 text-[10px] text-muted-2">
            <span className="rounded border border-border bg-white/[0.02] px-1.5 py-0.5">
              {common("activeFilters", { count: activeFilterCount })}
            </span>
            <button type="button" onClick={reset} className="text-accent hover:text-teal-200">
              {common("resetAll")}
            </button>
          </div>
        ) : null}
      </div>

      {risks.isLoading ? (
        <PageSkeleton cards={0} />
      ) : risks.isError ? (
        <ErrorState error={risks.error} onRetry={() => void risks.refetch()} />
      ) : risks.data && risks.data.items.length === 0 ? (
        <EmptyState
          icon={FileSearch}
          title={t("emptyTitle")}
          description={t("emptyBody")}
          action={
            activeFilterCount > 0 ? (
              <Button variant="secondary" size="sm" onClick={reset}>
                <FilterX />
                {common("clearFilters")}
              </Button>
            ) : undefined
          }
        />
      ) : (
        <>
          <div className="panel hidden overflow-hidden md:block">
            <div className="flex items-center justify-between border-b border-border-soft px-4 py-3">
              <div className="flex items-center gap-2">
                <span className="text-[10px] font-semibold uppercase tracking-[0.16em] text-muted-2">
                  {t("title")}
                </span>
                <span className="rounded border border-border bg-white/[0.02] px-1.5 py-0.5 font-mono text-[9px] text-muted-2">
                  {common("ofTotal", { shown: risks.data?.items.length ?? 0, total: risks.data?.total ?? 0 })}
                </span>
              </div>
              <span className="text-[10px] text-muted-2">{t("sortedBy", { sort: label("sort", sort) })}</span>
            </div>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{t("risk")}</TableHead>
                  <TableHead className="hidden xl:table-cell">{common("supplier")}</TableHead>
                  <TableHead>{t("score")}</TableHead>
                  <TableHead>{common("priority")}</TableHead>
                  <TableHead className="hidden lg:table-cell">{t("verification")}</TableHead>
                  <TableHead className="hidden md:table-cell">{common("status")}</TableHead>
                  <TableHead className="hidden sm:table-cell">{t("links")}</TableHead>
                  <TableHead />
                </TableRow>
              </TableHeader>
              <TableBody>
                {risks.data?.items.map((risk) => (
                  <RiskTableRow key={risk.id} risk={risk} />
                ))}
              </TableBody>
            </Table>
          </div>
          <div className="space-y-3 md:hidden">
            {risks.data?.items.map((risk) => (
              <RiskMobileCard key={risk.id} risk={risk} />
            ))}
          </div>
        </>
      )}

      <div className="flex flex-wrap items-center gap-3 text-[10px] text-muted-2">
        <span className="flex items-center gap-1.5">
          <span className="size-1.5 rounded-full bg-emerald-400" /> {t("legendVerified")}
        </span>
        <span className="flex items-center gap-1.5">
          <span className="size-1.5 rounded-full bg-amber-400" /> {t("legendNeedsReview")}
        </span>
        <span className="ml-auto">{common("notLegalAdvice")}</span>
      </div>
    </div>
  );
}
