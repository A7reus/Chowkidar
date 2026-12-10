import type { Metadata } from "next";
import Link from "next/link";
import { getTranslations } from "next-intl/server";
import { Compass } from "lucide-react";

import { Button } from "@/components/ui/button";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("errors");
  return { title: t("pageNotFoundTitle") };
}

export default async function NotFound() {
  const t = await getTranslations("errors");
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center px-6 text-center">
      <div className="mb-4 flex size-12 items-center justify-center rounded-full border border-border bg-white/[0.03] text-muted">
        <Compass className="size-5" aria-hidden="true" />
      </div>
      <p className="font-mono text-xs text-muted-2">404</p>
      <h1 className="mt-2 font-display text-xl font-semibold text-slate-100">{t("pageNotFoundTitle")}</h1>
      <p className="mt-2 max-w-sm text-sm text-muted">{t("pageNotFoundBody")}</p>
      <Button asChild variant="secondary" size="sm" className="mt-6">
        <Link href="/dashboard">{t("backToDashboard")}</Link>
      </Button>
    </main>
  );
}
