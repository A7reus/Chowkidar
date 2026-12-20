"use client";

import { useTranslations } from "next-intl";
import * as React from "react";

import { describeError } from "./errors";

/**
 * Returns a function that turns an error into a message in the active UI
 * language. `fallback` is used when there is nothing more specific to say.
 */
export function useErrorMessage() {
  const t = useTranslations("errors");
  return React.useCallback(
    (error: unknown, fallback?: string) => {
      const described = describeError(error, fallback !== undefined);
      if (described.kind === "key") return t(described.key);
      if (described.kind === "server") return described.message;
      return fallback ?? t("generic");
    },
    [t],
  );
}
