import { clsx, type ClassValue } from "clsx";
import { format, formatDistanceToNow, type Locale, parseISO } from "date-fns";
import { bn } from "date-fns/locale/bn";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/**
 * The date-fns locale for the active UI language. Switching language reloads the
 * page (see LanguageToggle), so `<html lang>` is fixed for the page's lifetime.
 * Dates are rendered client-side from fetched data; on the server this falls
 * back to English. Pass `locale` explicitly to override.
 */
function activeLanguage(locale?: string) {
  return locale ?? (typeof document === "undefined" ? "en" : document.documentElement.lang);
}

function dateLocale(locale?: string): Locale | undefined {
  return activeLanguage(locale) === "bn" ? bn : undefined;
}

/**
 * The Intl locale for numbers, following the active UI language like dates do.
 * Bengali keeps Latin digits (as the date-fns bn locale does for dates) with
 * Bangladeshi digit grouping.
 */
function numberLocale(locale?: string) {
  return activeLanguage(locale) === "bn" ? "bn-BD-u-nu-latn" : "en-US";
}

export function formatDate(
  value: string | Date | null | undefined,
  pattern = "dd MMM yyyy",
  locale?: string,
) {
  if (!value) return "—";
  try {
    const date = typeof value === "string" ? parseISO(value) : value;
    return format(date, pattern, { locale: dateLocale(locale) });
  } catch {
    return "—";
  }
}

export function formatDateTime(value: string | Date | null | undefined, locale?: string) {
  return formatDate(value, "dd MMM yyyy, HH:mm", locale);
}

export function formatRelative(value: string | Date | null | undefined, locale?: string) {
  if (!value) return "—";
  try {
    const date = typeof value === "string" ? parseISO(value) : value;
    return formatDistanceToNow(date, { addSuffix: true, locale: dateLocale(locale) });
  } catch {
    return "—";
  }
}

export function titleCase(value: string | null | undefined) {
  if (!value) return "";
  return value
    .replaceAll("_", " ")
    .replaceAll("-", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function initials(name: string | null | undefined) {
  if (!name) return "?";
  return name
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase())
    .join("");
}

export function formatNumber(value: number | null | undefined, locale?: string) {
  if (value == null) return "—";
  return new Intl.NumberFormat(numberLocale(locale)).format(value);
}

/** Formats a value that is already a percentage (62.5 → "62.5%"). */
export function formatPercent(value: number | null | undefined, digits = 1, locale?: string) {
  if (value == null) return "—";
  const number = new Intl.NumberFormat(numberLocale(locale), {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
  return `${number}%`;
}

export function shortHash(value: string | null | undefined, length = 10) {
  if (!value) return "—";
  return value.length <= length ? value : `${value.slice(0, length)}…`;
}

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  // Revoking synchronously can cancel the download in some browsers; give the
  // navigation a moment to start first.
  window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
}
