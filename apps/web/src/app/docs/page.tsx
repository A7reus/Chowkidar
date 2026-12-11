import {
  ArrowRight,
  ArrowUpRight,
  BadgeCheck,
  BookOpen,
  CircleAlert,
  Code2,
  Database,
  FileCheck2,
  Filter,
  Gauge,
  GitBranch,
  Globe2,
  Lock,
  Radio,
  RefreshCw,
  ScanSearch,
  ShieldCheck,
  UserCheck,
  Users,
  Waypoints,
  Wrench,
} from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { getTranslations } from "next-intl/server";

import { ArchitectureDiagram } from "@/components/docs/architecture-diagram";
import { StatusPanel } from "@/components/docs/status-panel";
import { LanguageToggle } from "@/components/shell/language-toggle";
import { API_URL } from "@/lib/api/client";

const REPO_URL = "https://github.com/A7reus/Chowkidar";
const LIVE_URL = "https://ch0wkidar.netlify.app";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("docs");
  return {
    title: t("metaTitle"),
    description: t("metaDescription"),
    alternates: { canonical: "/docs" },
    openGraph: {
      title: `Chowkidar · ${t("metaTitle")}`,
      description: t("metaDescription"),
      type: "website",
      url: "/docs",
      siteName: "Chowkidar",
    },
    twitter: {
      card: "summary_large_image",
      title: `Chowkidar · ${t("metaTitle")}`,
      description: t("metaDescription"),
    },
  };
}

const SECTIONS = [
  "problem",
  "product",
  "status",
  "pipeline",
  "architecture",
  "stack",
  "guardrails",
  "evaluation",
  "boundaries",
  "team",
] as const;

const PIPELINE = [
  { key: "ingest", icon: Database },
  { key: "triage", icon: Filter },
  { key: "extract", icon: ScanSearch },
  { key: "map", icon: Waypoints },
  { key: "score", icon: Gauge },
  { key: "remediate", icon: Wrench },
  { key: "verify", icon: ShieldCheck },
  { key: "repair", icon: RefreshCw },
  { key: "persist", icon: FileCheck2 },
] as const;

const STACK_ROWS = [
  "orchestration",
  "cloud",
  "local",
  "rag",
  "embeddings",
  "graph",
  "mcpBuilt",
  "mcpUsed",
  "data",
  "automation",
] as const;

const GUARDRAILS = ["verbatim", "legal", "injection", "pii", "roles", "uncertainty", "search"] as const;
const BOUNDARIES = ["pilot", "customers", "feeds", "freeTier", "legal", "tenancy"] as const;
const PRODUCT_STEPS = ["watch", "triage", "score", "verify", "approve", "report"] as const;
const DEMO_STEPS = ["1", "2", "3", "4", "5", "6", "7", "8"] as const;
const PROBLEM_POINTS = ["eu", "us", "bd", "ops"] as const;

function Section({
  id,
  kicker,
  title,
  children,
}: {
  id: string;
  kicker: string;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="scroll-mt-28 py-10 sm:py-14">
      <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-accent">{kicker}</p>
      <h2
        id={`${id}-title`}
        className="mt-2 font-display text-2xl font-semibold tracking-tight text-white sm:text-3xl"
      >
        {title}
      </h2>
      <div className="mt-5">{children}</div>
    </section>
  );
}

export default async function DocsPage() {
  const t = await getTranslations("docs");
  const p = await getTranslations("pipelineLive");
  const d = await getTranslations("dashboard");
  const nodeLabel: Record<(typeof PIPELINE)[number]["key"], string> = {
    ingest: d("stepIngest"),
    triage: p("triage"),
    extract: d("stepExtract"),
    map: d("stepMap"),
    score: d("stepScore"),
    remediate: d("stepRemediate"),
    verify: d("stepVerify"),
    repair: d("stepRepair"),
    persist: p("persist"),
  };

  return (
    <div className="relative min-h-screen">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[60] focus:rounded-md focus:bg-accent focus:px-3 focus:py-2 focus:text-sm focus:text-slate-950"
      >
        {t("skip")}
      </a>
      <div className="pointer-events-none absolute inset-x-0 top-0 h-[640px] grid-bg opacity-40" />

      <header className="sticky top-0 z-40 border-b border-border bg-[#060a12]/85 backdrop-blur-xl">
        <div className="mx-auto flex h-14 max-w-6xl items-center gap-3 px-4 sm:px-6">
          <Link href="/docs" className="flex items-center gap-2.5">
            <span className="flex size-8 items-center justify-center rounded-xl border border-accent/30 bg-gradient-to-br from-teal-400/20 to-sky-400/5 text-accent">
              <ShieldCheck className="size-4" aria-hidden />
            </span>
            <span className="font-display text-[15px] font-semibold tracking-tight text-white">
              Chowkidar
            </span>
            <span className="hidden rounded border border-border bg-white/[0.03] px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-muted sm:inline">
              Docs
            </span>
          </Link>
          <div className="ml-auto flex items-center gap-2">
            <LanguageToggle />
            <Link
              href="/login"
              className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-accent px-3 text-xs font-semibold text-slate-950 transition-colors hover:bg-teal-300"
            >
              {t("signIn")}
              <ArrowRight className="size-3.5" aria-hidden />
            </Link>
          </div>
        </div>
        <nav aria-label={t("navLabel")} className="border-t border-border-soft">
          <ul className="no-scrollbar mx-auto flex max-w-6xl gap-1 overflow-x-auto px-3 py-1.5 sm:px-5">
            {SECTIONS.map((section) => (
              <li key={section} className="shrink-0">
                <a
                  href={`#${section}`}
                  className="block rounded-md px-2.5 py-1 text-[11px] text-muted transition-colors hover:bg-white/[0.04] hover:text-white"
                >
                  {t(`nav.${section}`)}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      </header>

      <main id="main" className="relative mx-auto max-w-6xl px-4 sm:px-6">
        {/* Hero */}
        <section className="pb-6 pt-12 sm:pt-16" aria-labelledby="docs-title">
          <p className="inline-flex items-center gap-2 rounded-full border border-accent/20 bg-accent/[0.055] px-3 py-1.5 text-[10px] font-medium text-teal-200">
            <BookOpen className="size-3" aria-hidden />
            {t("eyebrow")}
          </p>
          <h1
            id="docs-title"
            className="mt-5 max-w-3xl font-display text-4xl font-semibold leading-[1.05] tracking-[-0.03em] sm:text-6xl"
          >
            <span className="text-gradient">{t("title")}</span>
          </h1>
          <p className="mt-5 max-w-3xl text-[15px] leading-relaxed text-slate-300 sm:text-base">
            {t("lead")}
          </p>
          <div className="mt-6 flex flex-wrap gap-2">
            <a
              href={LIVE_URL}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-accent px-4 text-xs font-semibold text-slate-950 hover:bg-teal-300"
            >
              {t("openApp")}
              <ArrowUpRight className="size-3.5" aria-hidden />
            </a>
            <a
              href={REPO_URL}
              target="_blank"
              rel="noreferrer"
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-border bg-white/[0.03] px-4 text-xs font-medium text-slate-200 hover:border-accent/30"
            >
              <GitBranch className="size-3.5" aria-hidden />
              {t("repo")}
            </a>
            <a
              href={`${API_URL}/docs`}
              target="_blank"
              rel="noreferrer"
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-border bg-white/[0.03] px-4 text-xs font-medium text-slate-200 hover:border-accent/30"
            >
              <Code2 className="size-3.5" aria-hidden />
              {t("apiDocs")}
            </a>
          </div>
          <dl className="mt-8 grid grid-cols-2 gap-2 lg:grid-cols-4">
            {[
              { value: "9", label: t("heroFacts.pipeline") },
              { value: "6", label: t("heroFacts.streams") },
              { value: "13/13", label: t("heroFacts.evals") },
              { value: "4", label: t("heroFacts.roles") },
            ].map((fact) => (
              <div key={fact.label} className="panel-soft px-4 py-3">
                <dt className="sr-only">{fact.label}</dt>
                <dd className="font-display text-2xl font-semibold text-white">{fact.value}</dd>
                <dd className="mt-0.5 text-[11px] leading-snug text-muted">{fact.label}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-5 flex items-start gap-2 text-[11px] text-muted-2">
            <CircleAlert className="mt-0.5 size-3.5 shrink-0 text-amber-300/80" aria-hidden />
            {t("disclaimer")}
          </p>
        </section>

        <Section id="problem" kicker={t("problem.kicker")} title={t("problem.title")}>
          <div className="grid gap-6 lg:grid-cols-[1.1fr_0.9fr]">
            <div className="space-y-4 text-sm leading-relaxed text-slate-300">
              <p>{t("problem.body")}</p>
              <p className="text-muted">{t("problem.gap")}</p>
            </div>
            <ul className="grid gap-2">
              {PROBLEM_POINTS.map((point) => (
                <li key={point} className="panel-soft flex gap-3 px-4 py-3 text-[13px] leading-relaxed text-slate-300">
                  <Globe2 className="mt-0.5 size-4 shrink-0 text-accent/80" aria-hidden />
                  {t(`problem.points.${point}`)}
                </li>
              ))}
            </ul>
          </div>
        </Section>

        <Section id="product" kicker={t("product.kicker")} title={t("product.title")}>
          <p className="max-w-3xl text-sm leading-relaxed text-slate-300">{t("product.body")}</p>
          <ol className="mt-5 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {PRODUCT_STEPS.map((step, index) => (
              <li key={step} className="panel p-4">
                <span className="font-mono text-[10px] text-accent">0{index + 1}</span>
                <p className="mt-1 text-[13px] leading-relaxed text-slate-300">{t(`product.steps.${step}`)}</p>
              </li>
            ))}
          </ol>
          <div className="mt-6 grid gap-4 lg:grid-cols-[1.4fr_0.6fr]">
            <div className="panel p-5">
              <h3 className="font-display text-base font-semibold text-white">{t("product.demoTitle")}</h3>
              <ol className="mt-3 space-y-2">
                {DEMO_STEPS.map((step) => (
                  <li key={step} className="flex gap-3 text-[13px] leading-relaxed text-slate-300">
                    <span className="flex size-5 shrink-0 items-center justify-center rounded-full border border-accent/30 bg-accent/10 font-mono text-[10px] text-accent">
                      {step}
                    </span>
                    {t(`product.demo.${step}`)}
                  </li>
                ))}
              </ol>
            </div>
            <div className="panel p-5">
              <h3 className="flex items-center gap-2 font-display text-base font-semibold text-white">
                <Lock className="size-4 text-accent" aria-hidden />
                {t("product.accessTitle")}
              </h3>
              <p className="mt-3 text-[13px] leading-relaxed text-slate-300">{t("product.access")}</p>
              <Link
                href="/login"
                className="mt-4 inline-flex items-center gap-1.5 text-xs font-medium text-teal-200 hover:underline"
              >
                {t("signIn")}
                <ArrowRight className="size-3.5" aria-hidden />
              </Link>
            </div>
          </div>
        </Section>

        <Section id="status" kicker={t("status.kicker")} title={t("status.title")}>
          <p className="mb-4 max-w-3xl text-sm leading-relaxed text-slate-300">{t("status.body")}</p>
          <StatusPanel />
        </Section>

        <Section id="pipeline" kicker={t("pipeline.kicker")} title={t("pipeline.title")}>
          <p className="max-w-3xl text-sm leading-relaxed text-slate-300">{t("pipeline.body")}</p>
          <ol className="mt-5 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {PIPELINE.map(({ key, icon: Icon }, index) => (
              <li key={key} className="panel relative p-4">
                <p className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-200">
                  <span className="font-mono text-[10px] text-accent">{index + 1}</span>
                  <Icon className="size-3.5 text-accent/80" aria-hidden />
                  {nodeLabel[key]}
                </p>
                <p className="mt-2 text-[12.5px] leading-relaxed text-muted">{t(`pipeline.nodes.${key}`)}</p>
              </li>
            ))}
          </ol>
          <div className="mt-4 grid gap-3 lg:grid-cols-3 [&>*]:min-w-0">
            <div className="panel glow-teal p-5">
              <h3 className="flex items-center gap-2 font-display text-base font-semibold text-white">
                <UserCheck className="size-4 text-accent" aria-hidden />
                {t("pipeline.gateTitle")}
              </h3>
              <p className="mt-2 text-[13px] leading-relaxed text-slate-300">{t("pipeline.gate")}</p>
            </div>
            <div className="panel p-5">
              <h3 className="flex items-center gap-2 font-display text-base font-semibold text-white">
                <Gauge className="size-4 text-accent" aria-hidden />
                {t("pipeline.scoreTitle")}
              </h3>
              <pre className="mt-2 overflow-x-auto whitespace-pre-wrap break-words rounded-lg border border-border-soft bg-[#060d18] p-3 font-mono text-[11px] text-teal-100">
                <code>score = ((severity×0.40 + likelihood×0.35 + exposure×0.25) / 4) × 100</code>
              </pre>
              <p className="mt-2 text-[12px] leading-relaxed text-muted">{t("pipeline.scoreNote")}</p>
            </div>
            <div className="panel p-5">
              <h3 className="flex items-center gap-2 font-display text-base font-semibold text-white">
                <Radio className="size-4 text-accent" aria-hidden />
                {t("pipeline.streamTitle")}
              </h3>
              <p className="mt-2 text-[13px] leading-relaxed text-slate-300">{t("pipeline.stream")}</p>
              <p className="mt-2 font-mono text-[10.5px] text-muted-2">
                GET /api/v1/pipeline/runs/&#123;id&#125;/events
              </p>
            </div>
          </div>
        </Section>

        <Section id="architecture" kicker={t("architecture.kicker")} title={t("architecture.title")}>
          <p className="mb-4 max-w-3xl text-sm leading-relaxed text-slate-300">{t("architecture.body")}</p>
          <ArchitectureDiagram />
        </Section>

        <Section id="stack" kicker={t("stack.kicker")} title={t("stack.title")}>
          <div className="panel overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-[12.5px]">
              <thead>
                <tr className="border-b border-border text-[10px] uppercase tracking-[0.14em] text-muted-2">
                  <th scope="col" className="px-4 py-3 font-semibold">{t("stack.layer")}</th>
                  <th scope="col" className="px-4 py-3 font-semibold">{t("stack.what")}</th>
                  <th scope="col" className="px-4 py-3 font-semibold">{t("stack.state")}</th>
                </tr>
              </thead>
              <tbody>
                {STACK_ROWS.map((row) => (
                  <tr key={row} className="border-b border-border-soft last:border-0">
                    <th scope="row" className="whitespace-nowrap px-4 py-3 align-top font-medium text-slate-100">
                      {t(`stack.rows.${row}.layer`)}
                    </th>
                    <td className="px-4 py-3 align-top leading-relaxed text-slate-300">{t(`stack.rows.${row}.what`)}</td>
                    <td className="px-4 py-3 align-top text-muted">{t(`stack.rows.${row}.state`)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>

        <Section id="guardrails" kicker={t("guardrails.kicker")} title={t("guardrails.title")}>
          <ul className="grid gap-2 sm:grid-cols-2">
            {GUARDRAILS.map((item) => (
              <li key={item} className="panel-soft flex gap-3 px-4 py-3 text-[13px] leading-relaxed text-slate-300">
                <ShieldCheck className="mt-0.5 size-4 shrink-0 text-emerald-300/80" aria-hidden />
                {t(`guardrails.items.${item}`)}
              </li>
            ))}
          </ul>
        </Section>

        <Section id="evaluation" kicker={t("evaluation.kicker")} title={t("evaluation.title")}>
          <div className="grid gap-3 lg:grid-cols-2">
            <div className="panel p-5 text-[13px] leading-relaxed text-slate-300">
              <p>{t("evaluation.golden")}</p>
              <p className="mt-3 text-muted">{t("evaluation.goldenCaveat")}</p>
            </div>
            <div className="space-y-3">
              <div className="panel p-5 text-[13px] leading-relaxed text-slate-300">{t("evaluation.retrieval")}</div>
              <div className="panel p-5 text-[13px] leading-relaxed text-slate-300">{t("evaluation.tests")}</div>
            </div>
          </div>
        </Section>

        <Section id="boundaries" kicker={t("boundaries.kicker")} title={t("boundaries.title")}>
          <ul className="grid gap-2 sm:grid-cols-2">
            {BOUNDARIES.map((item) => (
              <li key={item} className="panel-soft flex gap-3 px-4 py-3 text-[13px] leading-relaxed text-slate-300">
                <CircleAlert className="mt-0.5 size-4 shrink-0 text-amber-300/80" aria-hidden />
                {t(`boundaries.items.${item}`)}
              </li>
            ))}
          </ul>
        </Section>

        <Section id="team" kicker={t("team.kicker")} title={t("team.title")}>
          <div className="grid gap-3 lg:grid-cols-2">
            <div className="panel p-5">
              <p className="flex items-center gap-2 font-display text-lg font-semibold text-white">
                <Users className="size-4 text-accent" aria-hidden />
                JU_StackMind
              </p>
              <p className="mt-2 text-[13px] leading-relaxed text-slate-300">{t("team.body")}</p>
            </div>
            <div className="panel p-5">
              <h3 className="font-display text-base font-semibold text-white">{t("team.linksTitle")}</h3>
              <ul className="mt-3 space-y-2 text-[13px]">
                {[
                  { label: t("team.links.app"), href: LIVE_URL },
                  { label: t("team.links.repo"), href: REPO_URL },
                  { label: t("team.links.api"), href: `${API_URL}/docs` },
                  { label: t("team.links.health"), href: `${API_URL}/healthz` },
                  { label: t("team.links.status"), href: `${API_URL}/api/v1/public/status` },
                ].map((link) => (
                  <li key={link.href}>
                    <a
                      href={link.href}
                      target="_blank"
                      rel="noreferrer"
                      className="group flex items-center justify-between gap-3 rounded-lg border border-border-soft bg-white/[0.015] px-3 py-2 text-slate-200 hover:border-accent/30"
                    >
                      <span>{link.label}</span>
                      <span className="flex min-w-0 items-center gap-1 truncate font-mono text-[10.5px] text-muted-2 group-hover:text-teal-200">
                        <span className="truncate">{link.href.replace(/^https?:\/\//, "")}</span>
                        <ArrowUpRight className="size-3 shrink-0" aria-hidden />
                      </span>
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </Section>
      </main>

      <footer className="border-t border-border-soft">
        <div className="mx-auto flex max-w-6xl flex-col gap-2 px-4 py-6 text-[11px] text-muted-2 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <span className="flex items-center gap-2">
            <BadgeCheck className="size-3.5 text-accent/70" aria-hidden />
            {t("footer")}
          </span>
          <span>JU_StackMind · {t("team.license")}</span>
        </div>
      </footer>
    </div>
  );
}
