import { afterEach, describe, expect, it, vi } from "vitest";

import { apiFetch } from "./client";
import { setApiToken, setTokenRefresher } from "./token";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

const nowSeconds = () => Math.floor(Date.now() / 1000);

afterEach(() => {
  vi.unstubAllGlobals();
  setTokenRefresher(null);
  setApiToken(null);
});

describe("apiFetch token refresh", () => {
  it("refreshes an expired token before sending the request", async () => {
    setApiToken("old", nowSeconds() - 10);
    const refresher = vi.fn(async () => {
      setApiToken("new", nowSeconds() + 3600);
      return true;
    });
    setTokenRefresher(refresher);
    const seen: (string | null)[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init?: RequestInit) => {
        seen.push(new Headers(init?.headers).get("Authorization"));
        return json(200, { ok: true });
      }),
    );

    await expect(apiFetch("/api/v1/risks")).resolves.toEqual({ ok: true });
    expect(refresher).toHaveBeenCalledTimes(1);
    expect(seen).toEqual(["Bearer new"]);
  });

  it("does not refresh a token that is still valid", async () => {
    setApiToken("fresh", nowSeconds() + 3600);
    const refresher = vi.fn(async () => true);
    setTokenRefresher(refresher);
    vi.stubGlobal("fetch", vi.fn(async () => json(200, {})));
    await apiFetch("/api/v1/risks");
    expect(refresher).not.toHaveBeenCalled();
  });

  it("retries once with the new token after a 401", async () => {
    setApiToken("revoked", nowSeconds() + 3600);
    setTokenRefresher(async () => {
      setApiToken("new", nowSeconds() + 3600);
      return true;
    });
    const seen: (string | null)[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init?: RequestInit) => {
        const auth = new Headers(init?.headers).get("Authorization");
        seen.push(auth);
        return auth === "Bearer new" ? json(200, { ok: true }) : json(401, { detail: "expired" });
      }),
    );

    await expect(apiFetch("/api/v1/risks")).resolves.toEqual({ ok: true });
    expect(seen).toEqual(["Bearer revoked", "Bearer new"]);
  });

  it("surfaces the 401 when the refresh fails", async () => {
    setApiToken("revoked", nowSeconds() + 3600);
    setTokenRefresher(async () => false);
    const fetchMock = vi.fn(async () => json(401, { detail: "expired" }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(apiFetch("/api/v1/risks")).rejects.toMatchObject({ status: 401 });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("never refreshes around the auth endpoints themselves", async () => {
    setApiToken("old", nowSeconds() - 10);
    const refresher = vi.fn(async () => true);
    setTokenRefresher(refresher);
    vi.stubGlobal("fetch", vi.fn(async () => json(401, { detail: "bad refresh token" })));
    await expect(
      apiFetch("/api/v1/auth/refresh", { method: "POST", body: { refresh_token: "x" } }),
    ).rejects.toMatchObject({ status: 401 });
    expect(refresher).not.toHaveBeenCalled();
  });
});
