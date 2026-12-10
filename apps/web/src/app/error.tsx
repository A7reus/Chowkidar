"use client";

import { useEffect } from "react";
import { useTranslations } from "next-intl";
import { AlertCircle, RefreshCw } from "lucide-react";

import { Button } from "@/components/ui/button";

// Route-level error boundary: a crash in one view keeps the shell usable.
export default function RouteError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  const t = useTranslations("errors");
  useEffect(() => {
    console.error(error);
  }, [error]);
  return (
    <div role="alert" className="flex min-h-[50vh] flex-col items-center justify-center px-6 text-center">
      <div className="mb-3 flex size-11 items-center justify-center rounded-full border border-rose-400/25 bg-rose-400/10 text-rose-300">
        <AlertCircle className="size-5" aria-hidden="true" />
      </div>
      <h1 className="font-display text-base font-semibold text-slate-100">{t("viewErrorTitle")}</h1>
      <p className="mt-1 max-w-md text-xs leading-relaxed text-muted">{t("generic")}</p>
      {error.digest ? <p className="mt-2 font-mono text-[10px] text-muted-2">{error.digest}</p> : null}
      <Button variant="secondary" size="sm" className="mt-4" onClick={reset}>
        <RefreshCw aria-hidden="true" />
        {t("retry")}
      </Button>
    </div>
  );
}
