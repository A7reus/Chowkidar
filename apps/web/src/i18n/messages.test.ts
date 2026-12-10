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
  // Technical names kept in Latin script in both locales.
  "settings.webhooksSignedYes",
  "insights.hhi",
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

/**
 * ICU argument names, e.g. {count} or {count, plural, ...}. Select/plural option
 * bodies are messages in their own right, so their text (which differs per
 * locale) is never mistaken for an argument; arguments nested inside them are
 * still collected.
 */
function placeholders(value: string): string[] {
  const names: string[] = [];
  let i = 0;
  const readMessage = (stopAtClose: boolean) => {
    while (i < value.length) {
      const ch = value[i];
      if (ch === "'" && value[i + 1] === "'") {
        i += 2;
      } else if (ch === "{") {
        i += 1;
        readArgument();
      } else if (ch === "}" && stopAtClose) {
        i += 1;
        return;
      } else {
        i += 1;
      }
    }
  };
  const readArgument = () => {
    const start = i;
    while (i < value.length && value[i] !== "," && value[i] !== "}") i += 1;
    names.push(value.slice(start, i).trim());
    if (value[i] === "}") {
      i += 1;
      return;
    }
    i += 1; // ","
    const typeStart = i;
    while (i < value.length && value[i] !== "," && value[i] !== "}") i += 1;
    const type = value.slice(typeStart, i).trim();
    if (value[i] === "}") {
      i += 1;
      return;
    }
    i += 1; // ","
    if (type === "plural" || type === "select" || type === "selectordinal") {
      // Options: <key> {message} ... until the argument's closing brace.
      while (i < value.length) {
        while (i < value.length && /\s/.test(value[i])) i += 1;
        if (value[i] === "}") {
          i += 1;
          return;
        }
        while (i < value.length && value[i] !== "{") i += 1;
        i += 1;
        readMessage(true);
      }
    } else {
      // Style argument such as {n, number, ::percent}: skip to the close.
      while (i < value.length && value[i] !== "}") i += 1;
      i += 1;
    }
  };
  readMessage(false);
  return names.sort();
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

  it("reads ICU argument names, not select or plural option text", () => {
    expect(placeholders("{title}: {score} ({side, select, high {above} other {below}})")).toEqual([
      "score",
      "side",
      "title",
    ]);
    expect(placeholders("{n, plural, one {# item from {source}} other {# items}}")).toEqual([
      "n",
      "source",
    ]);
    expect(placeholders("{share, number, ::percent} of '{'literal'}'")).toContain("share");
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
