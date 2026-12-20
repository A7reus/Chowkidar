import { describe, expect, it } from "vitest";

import {
  cn,
  formatDate,
  formatDateTime,
  formatRelative,
  formatNumber,
  formatPercent,
  initials,
  shortHash,
  titleCase,
} from "./utils";

describe("ui formatting helpers", () => {
  it("merges conflicting tailwind classes", () => {
    expect(cn("px-2 text-sm", "px-4", false && "hidden")).toBe("text-sm px-4");
  });

  it("formats ISO dates and falls back safely", () => {
    expect(formatDate("2026-10-23T10:00:00Z", "dd MMM yyyy")).toBe("23 Oct 2026");
    expect(formatDate(null)).toBe("—");
    expect(formatDate("not-a-date")).toBe("—");
  });

  it("formats dates in Bengali when the bn locale is active", () => {
    expect(formatDate("2026-10-23T10:00:00Z", "dd MMMM yyyy", "bn")).toBe("23 অক্টোবর 2026");
    expect(formatRelative(new Date(Date.now() - 3 * 86_400_000), "bn")).toContain("আগে");
    expect(formatRelative(new Date(Date.now() - 3 * 86_400_000), "en")).toBe("3 days ago");
  });

  it("humanizes snake, kebab, and action identifiers", () => {
    expect(titleCase("forced_labour-risk")).toBe("Forced Labour Risk");
    expect(titleCase(null)).toBe("");
  });

  it("derives initials safely", () => {
    expect(initials("Rafiq Hasan")).toBe("RH");
    expect(initials("Ayesha")).toBe("A");
    expect(initials("")).toBe("?");
  });

  it("formats counts and percentages", () => {
    expect(formatNumber(1234)).toBe("1,234");
    expect(formatNumber(null)).toBe("—");
    expect(formatPercent(62.5, 1)).toBe("62.5%");
    expect(formatPercent(62.5, 0)).toBe("63%");
    expect(formatPercent(null)).toBe("—");
  });

  it("formats numbers and date-times in the active UI language", () => {
    expect(formatNumber(1234567, "bn")).toBe("12,34,567");
    expect(formatPercent(87.5, 0, "bn")).toBe("88%");
    expect(formatDateTime("2026-10-23T10:05:00Z", "en")).toMatch(/^23 Oct 2026, \d{2}:05$/);
  });

  it("shortens hashes and handles empty values", () => {
    expect(shortHash("abcdef0123456789", 8)).toBe("abcdef01…");
    expect(shortHash("abc", 8)).toBe("abc");
    expect(shortHash(null)).toBe("—");
  });

});
