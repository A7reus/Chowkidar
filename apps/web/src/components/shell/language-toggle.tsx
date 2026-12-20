"use client";

import { Languages } from "lucide-react";
import { useLocale } from "next-intl";
import * as React from "react";

import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";

function persistLocale(locale: "en" | "bn") {
  document.cookie = `NEXT_LOCALE=${locale}; path=/; max-age=31536000; samesite=lax`;
  window.location.reload();
}

export function LanguageToggle({ className }: { className?: string }) {
  const locale = useLocale();
  return (
    <div
      className={cn(
        "inline-flex items-center rounded-lg border border-border bg-[#08111f]/80 p-0.5",
        className,
      )}
    >
      <button
        type="button"
        onClick={() => persistLocale("en")}
        className={cn(
          "rounded-md px-2 py-1 text-[10px] font-semibold uppercase tracking-wider transition-colors",
          locale === "en" ? "bg-white/[0.08] text-white" : "text-muted hover:text-slate-200",
        )}
        aria-pressed={locale === "en"}
      >
        EN
      </button>
      <button
        type="button"
        onClick={() => persistLocale("bn")}
        className={cn(
          "rounded-md px-2 py-1 text-[10px] font-semibold transition-colors",
          locale === "bn" ? "bg-white/[0.08] text-white" : "text-muted hover:text-slate-200",
        )}
        aria-pressed={locale === "bn"}
      >
        বাংলা
      </button>
    </div>
  );
}

/**
 * Menu item that switches the UI language. The item itself handles selection
 * (click, Enter or Space), so there is no nested interactive control. The
 * label is the target language's own name for itself.
 */
export function LanguageMenuItem() {
  const locale = useLocale();
  return (
    <DropdownMenuItem
      lang={locale === "en" ? "bn" : "en"}
      onSelect={() => persistLocale(locale === "en" ? "bn" : "en")}
    >
      <Languages className="size-4 text-muted" />
      {locale === "en" ? "বাংলায় দেখুন" : "View in English"}
    </DropdownMenuItem>
  );
}
