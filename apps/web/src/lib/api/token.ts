let apiToken: string | null = null;
/** Access-token expiry in epoch seconds, when the API reported one. */
let apiTokenExpiresAt: number | null = null;
let refresher: (() => Promise<boolean>) | null = null;

/** Refresh this long before expiry so a request does not race the deadline. */
const REFRESH_MARGIN_MS = 60_000;

export function setApiToken(token: string | null, expiresAt: number | null = null) {
  apiToken = token;
  apiTokenExpiresAt = token ? expiresAt : null;
}

export function getApiToken() {
  return apiToken;
}

/** Registered by the auth store; returns true when a new access token was issued. */
export function setTokenRefresher(fn: (() => Promise<boolean>) | null) {
  refresher = fn;
}

export function tokenNeedsRefresh(now = Date.now()) {
  return (
    apiToken !== null &&
    apiTokenExpiresAt !== null &&
    apiTokenExpiresAt * 1000 <= now + REFRESH_MARGIN_MS
  );
}

export async function refreshApiToken(): Promise<boolean> {
  if (!refresher) return false;
  try {
    return await refresher();
  } catch {
    return false;
  }
}
