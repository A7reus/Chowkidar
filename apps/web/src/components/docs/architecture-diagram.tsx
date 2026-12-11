import {
  ArrowDown,
  ArrowRight,
  BadgeCheck,
  Bot,
  Database,
  FileText,
  Globe2,
  Layers,
  Plug,
  Search,
  UserCheck,
  Workflow,
} from "lucide-react";
import { getTranslations } from "next-intl/server";

import { cn } from "@/lib/utils";

type BoxProps = {
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  sub?: string;
  tone?: "teal" | "sky" | "violet" | "amber" | "rose" | "slate";
  className?: string;
  dashed?: boolean;
};

const TONES: Record<NonNullable<BoxProps["tone"]>, string> = {
  teal: "border-teal-400/30 bg-teal-400/[0.05] text-teal-200",
  sky: "border-sky-400/30 bg-sky-400/[0.05] text-sky-200",
  violet: "border-violet-400/30 bg-violet-400/[0.05] text-violet-200",
  amber: "border-amber-400/30 bg-amber-400/[0.05] text-amber-200",
  rose: "border-rose-400/30 bg-rose-400/[0.05] text-rose-200",
  slate: "border-border bg-white/[0.02] text-slate-200",
};

function Box({ icon: Icon, title, sub, tone = "slate", className, dashed }: BoxProps) {
  return (
    <div
      className={cn(
        "rounded-xl border px-3 py-2.5",
        TONES[tone],
        dashed && "border-dashed",
        className,
      )}
    >
      <p className="flex items-center gap-2 text-[12px] font-semibold">
        <Icon className="size-3.5 shrink-0" aria-hidden />
        {title}
      </p>
      {sub ? <p className="mt-1 text-[10.5px] leading-snug text-muted">{sub}</p> : null}
    </div>
  );
}

function Down({ className }: { className?: string }) {
  return (
    <div className={cn("flex justify-center py-1 text-muted-2", className)} aria-hidden>
      <ArrowDown className="size-4" />
    </div>
  );
}

function Right() {
  return (
    <div className="flex items-center justify-center text-muted-2" aria-hidden>
      <ArrowRight className="size-4 max-md:rotate-90" />
    </div>
  );
}

/**
 * The system diagram, drawn in HTML so it reflows on small screens and every
 * label is real, translatable text (no image of text).
 */
export async function ArchitectureDiagram() {
  const t = await getTranslations("docs.architecture");
  return (
    <figure
      className="panel dot-bg overflow-hidden p-4 sm:p-6"
      role="group"
      aria-labelledby="arch-title"
      aria-describedby="arch-desc"
    >
      <p id="arch-title" className="sr-only">
        {t("diagramTitle")}
      </p>
      <p id="arch-desc" className="sr-only">
        {t("diagramDesc")}
      </p>

      <div className="grid gap-2 md:grid-cols-[1fr_auto_minmax(0,0.75fr)]">
        <Box icon={Globe2} title={t("sources")} sub={t("sourcesSub")} tone="sky" />
        <Right />
        <div className="grid gap-2">
          <Box icon={Plug} title={t("connectors")} tone="slate" />
          <Box icon={Bot} title={t("fetchMcp")} tone="violet" dashed />
        </div>
      </div>

      <Down />
      <Box
        icon={Database}
        title={t("postgres")}
        sub={t("postgresSub")}
        tone="teal"
        className="mx-auto md:max-w-xl"
      />
      <Down />

      <div className="grid gap-3 md:grid-cols-2">
        <div className="space-y-2 rounded-2xl border border-border-soft bg-[#070f1b]/60 p-2.5">
          <Box icon={Workflow} title={t("pipelineBox")} sub={t("pipelineSub")} tone="teal" />
          <Down className="py-0" />
          <Box icon={Bot} title={t("llm")} sub={t("llmSub")} tone="violet" dashed />
        </div>
        <div className="space-y-2 rounded-2xl border border-border-soft bg-[#070f1b]/60 p-2.5">
          <Box icon={Layers} title={t("evidence")} sub={t("evidenceSub")} tone="sky" />
          <Down className="py-0" />
          <Box icon={Search} title={t("search")} tone="sky" />
        </div>
      </div>

      <Down />
      <div className="grid gap-2 md:grid-cols-[1fr_auto_1fr_auto_1fr]">
        <Box icon={UserCheck} title={t("approval")} tone="amber" />
        <Right />
        <Box icon={BadgeCheck} title={t("audit")} tone="amber" />
        <Right />
        <Box icon={FileText} title={t("reports")} tone="amber" />
      </div>

      <div className="mt-3 rounded-xl border border-border bg-white/[0.03] px-3 py-2 text-center text-[11px] text-slate-300">
        {t("surfaces")}
      </div>
      <figcaption className="mt-3 text-[11px] leading-relaxed text-muted">{t("hosting")}</figcaption>
    </figure>
  );
}
