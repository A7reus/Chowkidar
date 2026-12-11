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
function dateLocale(locale?: string): Locale | undefined {
  const lang = locale ?? (typeof document === "undefined" ? "en" : document.documentElement.lang);
  return lang === "bn" ? bn : undefined;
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

export function formatDateTime(value: string | Date | null | undefined) {
  return formatDate(value, "dd MMM yyyy, HH:mm");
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

export function truncate(value: string, length = 80) {
  return value.length > length ? `${value.slice(0, length - 1)}…` : value;
}

export function formatNumber(value: number | null | undefined) {
  if (value == null) return "—";
  return new Intl.NumberFormat("en-US").format(value);
}

export function formatPercent(value: number | null | undefined, digits = 1) {
  if (value == null) return "—";
  return `${value.toFixed(digits)}%`;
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
  URL.revokeObjectURL(url);
}

export function humanizeAction(action: string) {
  return action
    .replaceAll(".", " · ")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function pluralize(count: number, singular: string, plural = `${singular}s`) {
  return `${count} ${count === 1 ? singular : plural}`;
}
