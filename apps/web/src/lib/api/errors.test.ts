import { describe, expect, it } from "vitest";

import { ApiError } from "./client";
import { describeError } from "./errors";

describe("describeError", () => {
  it("maps known statuses to translated keys", () => {
    expect(describeError(new ApiError(0, "Could not reach the Chowkidar API."))).toEqual({ kind: "key", key: "network" });
    expect(describeError(new ApiError(403, "x"))).toEqual({ kind: "key", key: "forbidden" });
    expect(describeError(new ApiError(404, "x", { detail: "Risk not found" }))).toEqual({ kind: "key", key: "notFound" });
    expect(describeError(new ApiError(429, "x"))).toEqual({ kind: "key", key: "rateLimited" });
  });

  it("keeps the API's own detail for other statuses", () => {
    expect(describeError(new ApiError(422, "x", { detail: [{ msg: "title too short" }] }))).toEqual({
      kind: "server",
      message: "title too short",
    });
    expect(describeError(new ApiError(500, "The request failed."))).toEqual({ kind: "key", key: "generic" });
  });

  it("uses the caller's fallback for sign-in failures and unknown errors", () => {
    expect(describeError(new ApiError(401, "x", { detail: "Invalid credentials" }), true)).toEqual({ kind: "fallback" });
    expect(describeError(new ApiError(401, "x"))).toEqual({ kind: "key", key: "unauthorized" });
    expect(describeError(new Error("boom"), true)).toEqual({ kind: "fallback" });
    expect(describeError(new Error("boom"))).toEqual({ kind: "key", key: "generic" });
  });
});
