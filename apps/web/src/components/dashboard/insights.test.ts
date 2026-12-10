import { describe, expect, it } from "vitest";

import bn from "../../../messages/bn.json";
import en from "../../../messages/en.json";
import { buildTree } from "./exposure-treemap";
import { buildGrid, LIKELIHOODS, riskListHref, SEVERITIES } from "./risk-heatmap";

describe("risk heat-map grid", () => {
  it("fills every severity x likelihood cell, defaulting to zero", () => {
    const grid = buildGrid([
      { severity: "high", likelihood: "possible", risk_count: 2, open_count: 1, max_score: 75 },
      { severity: "critical", likelihood: "likely", risk_count: 1, open_count: 1, max_score: 100 },
    ]);
    expect(grid).toHaveLength(SEVERITIES.length * LIKELIHOODS.length);
    expect(grid[0]).toMatchObject({ severity: "critical", likelihood: "rare", count: 0 });
    expect(grid.find((c) => c.severity === "high" && c.likelihood === "possible")).toMatchObject({
      count: 2,
      open: 1,
    });
    expect(grid.reduce((sum, c) => sum + c.count, 0)).toBe(3);
  });

  it("links a cell to the filtered risk register", () => {
    expect(riskListHref({ severity: "high", likelihood: "possible" })).toBe(
      "/risks?severity=high&likelihood=possible",
    );
  });
});

describe("supplier exposure treemap", () => {
  it("groups suppliers by tier in a stable order", () => {
    const share = (id: string, tier: number | null, total: number) => ({
      supplier_id: id,
      name: id,
      tier,
      open_risks: 1,
      total_score: total,
      share: 0,
    });
    const tree = buildTree([share("a", 3, 10), share("b", 1, 30), share("c", 1, 5), share("d", null, 2)]);
    expect(tree.children?.map((group) => group.name)).toEqual(["1", "3", "?"]);
    expect(tree.children?.[0].children?.map((leaf) => leaf.name)).toEqual(["b", "c"]);
  });
});

describe("insights messages", () => {
  it("has every English key translated into Bengali", () => {
    expect(Object.keys(bn.insights).sort()).toEqual(Object.keys(en.insights).sort());
    for (const value of Object.values(bn.insights)) expect(value.length).toBeGreaterThan(0);
  });
});
