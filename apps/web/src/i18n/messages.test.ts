import { describe, expect, it } from "vitest";

import bn from "../../messages/bn.json";
import en from "../../messages/en.json";

type Messages = { [key: string]: string | Messages };

/**
 * Keys whose Bengali value may legitimately equal the English one: language
 * names shown in their own script, and example email addresses.
 */
const IDENTICAL_ALLOWED = new Set([
  "common.english",
  "common.bengali",
  "login.emailPlaceholder",
]);

function flatten(messages: Messages, prefix = ""): Map<string, string> {
  const entries = new Map<string, string>();
  for (const [key, value] of Object.entries(messages)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (typeof value === "string") {
      entries.set(path, value);
    } else {
      for (const [childPath, childValue] of flatten(value, path)) {
        entries.set(childPath, childValue);
      }
    }
  }
  return entries;
}

const enMessages = flatten(en as Messages);
const bnMessages = flatten(bn as Messages);

function placeholders(value: string) {
  // Top-level ICU argument names such as {count} or {count, plural, ...}.
  return [...value.matchAll(/\{\s*([a-zA-Z0-9_]+)\s*[,}]/g)].map((match) => match[1]).sort();
}

describe("locale message files", () => {
  it("define the same keys in English and Bengali", () => {
    const missingInBn = [...enMessages.keys()].filter((key) => !bnMessages.has(key));
    const missingInEn = [...bnMessages.keys()].filter((key) => !enMessages.has(key));
    expect({ missingInBn, missingInEn }).toEqual({ missingInBn: [], missingInEn: [] });
  });

  it("translate every Bengali value instead of copying the English", () => {
    const untranslated = [...enMessages]
      .filter(([key, value]) => !IDENTICAL_ALLOWED.has(key) && bnMessages.get(key) === value)
      .map(([key]) => key);
    expect(untranslated).toEqual([]);
  });

  it("use the same placeholders in both locales", () => {
    const mismatched = [...enMessages]
      .filter(([key]) => bnMessages.has(key))
      .filter(([key, value]) => {
        const bnValue = bnMessages.get(key) ?? "";
        return [...new Set(placeholders(value))].join() !== [...new Set(placeholders(bnValue))].join();
      })
      .map(([key]) => key);
    expect(mismatched).toEqual([]);
  });

  it("does not contain empty values", () => {
    const empty = [...enMessages, ...bnMessages].filter(([, value]) => value.trim() === "").map(([key]) => key);
    expect(empty).toEqual([]);
  });
});
