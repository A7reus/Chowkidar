import { useTranslations } from "next-intl";
import * as React from "react";

import { titleCase } from "@/lib/utils";

/**
 * Groups of API enum values that have translated display labels under
 * `common.labels.<group>` in the message files.
 */
export type LabelGroup =
  | "priority"
  | "status"
  | "role"
  | "category"
  | "likelihood"
  | "exposure"
  | "entity"
  | "evidenceRole"
  | "sort"
  | "auditAction";

/**
 * Converts an API enum value such as `needs_review` or `risk.status_changed`
 * to a message key (`needsReview`, `riskStatusChanged`).
 */
export function labelKey(value: string) {
  return value.replace(/[._-]+([a-zA-Z0-9])/g, (_, letter: string) => letter.toUpperCase());
}

/**
 * Returns a function that maps an API enum value to its translated label.
 * Unknown values fall back to a title-cased version of the raw value, so new
 * enum members still render while their translation is missing. Only the
 * displayed text changes; callers keep sending the raw value to the API.
 */
export function useEnumLabel() {
  const t = useTranslations("common.labels");
  return React.useCallback(
    (group: LabelGroup, value: string | null | undefined) => {
      if (!value) return "";
      const key = `${group}.${labelKey(value)}`;
      return t.has(key) ? t(key) : titleCase(value);
    },
    [t],
  );
}
