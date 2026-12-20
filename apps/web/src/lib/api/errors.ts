import { ApiError } from "./client";

/** Keys under `errors.*` in the message files. */
export type ErrorMessageKey =
  | "generic"
  | "network"
  | "unauthorized"
  | "forbidden"
  | "notFound"
  | "conflict"
  | "rateLimited"
  | "timeout";

export type ErrorDescription =
  | { kind: "key"; key: ErrorMessageKey }
  | { kind: "server"; message: string }
  | { kind: "fallback" };

/**
 * Decide how to describe an error to the user. Client-side messages in
 * client.ts are English, so known HTTP statuses map to translated `errors.*`
 * keys. Other API errors show the API's own detail (e.g. a validation
 * message), and anything else uses the caller's fallback.
 */
export function describeError(error: unknown, hasFallback = false): ErrorDescription {
  if (!(error instanceof ApiError)) return hasFallback ? { kind: "fallback" } : { kind: "key", key: "generic" };
  switch (error.status) {
    case 0:
      return { kind: "key", key: "network" };
    case 401:
      // On sign-in a 401 means bad credentials: let the caller's text say so.
      return hasFallback ? { kind: "fallback" } : { kind: "key", key: "unauthorized" };
    case 403:
      return { kind: "key", key: "forbidden" };
    case 404:
      return { kind: "key", key: "notFound" };
    case 408:
      return { kind: "key", key: "timeout" };
    case 409:
      return { kind: "key", key: "conflict" };
    case 429:
      return { kind: "key", key: "rateLimited" };
    default:
      if (error.serverMessage) return { kind: "server", message: error.serverMessage };
      return hasFallback ? { kind: "fallback" } : { kind: "key", key: "generic" };
  }
}
