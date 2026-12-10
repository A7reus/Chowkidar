"use client";

import { hierarchy, treemap, treemapSquarify } from "d3-hierarchy";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import * as React from "react";

import { SectionHeading } from "@/components/common/page-header";
import type { ConcentrationShare } from "@/lib/api/types";
import { useElementWidth } from "@/lib/use-element-width";

interface TreeDatum {
  name: string;
  tier?: number | null;
  share?: ConcentrationShare;
  children?: TreeDatum[];
}

// Identity colour follows the tier (fixed order), never the rank.
const TIER_COLORS: Record<string, string> = {
  "1": "var(--accent-2)",
  "2": "var(--accent-3)",
  "3": "var(--accent)",
};
const OTHER_COLOR = "var(--muted)";

export function buildTree(shares: ConcentrationShare[]): TreeDatum {
  const byTier = new Map<string, ConcentrationShare[]>();
  for (const share of shares) {
    const key = share.tier == null ? "?" : String(share.tier);
    byTier.set(key, [...(byTier.get(key) ?? []), share]);
  }
  return {
    name: "root",
    children: [...byTier.entries()]
      // Tier 1, 2, 3 ... with an unknown tier last.
      .sort(([a], [b]) => (a === "?" ? 99 : Number(a)) - (b === "?" ? 99 : Number(b)))
      .map(([tier, items]) => ({
        name: tier,
        tier: tier === "?" ? null : Number(tier),
        children: items.map((share) => ({ name: share.name, tier: share.tier, share })),
      })),
  };
}

export function ExposureTreemap({ shares }: { shares: ConcentrationShare[] }) {
  const t = useTranslations("insights");
  const router = useRouter();
  const [ref, width] = useElementWidth<HTMLDivElement>();
  const [active, setActive] = React.useState<string | null>(null);
  const height = Math.round(Math.min(300, Math.max(200, width * 0.5)));

  const layout = React.useMemo(() => {
    const root = hierarchy(buildTree(shares))
      .sum((d) => (d.share ? d.share.total_score : 0))
      // Tiers keep their reading order (1, 2, 3); suppliers inside a tier are
      // largest first, which is what squarify lays out best.
      .sort((a, b) =>
        a.depth === 1 && b.depth === 1
          ? (a.data.tier ?? 99) - (b.data.tier ?? 99)
          : (b.value ?? 0) - (a.value ?? 0),
      );
    return treemap<TreeDatum>()
      .tile(treemapSquarify)
      .size([width, height])
      .paddingOuter(2)
      .paddingTop(18)
      .paddingInner(2)
      .round(true)(root);
  }, [shares, width, height]);

  const pct = (value: number) => `${(value * 100).toFixed(1)}%`;
  const describe = (share: ConcentrationShare) =>
    t("treemapCell", {
      name: share.name,
      tier: share.tier ?? "?",
      score: share.total_score.toFixed(1),
      share: pct(share.share),
      risks: share.open_risks,
    });
  const tierLabel = (tier: number | null | undefined) => t("tier", { tier: tier ?? "?" });

  return (
    <div className="panel flex h-full flex-col p-5">
      <SectionHeading title={t("treemapTitle")} description={t("treemapSub")} />
      <div ref={ref} className="mt-4 w-full">
        {shares.length === 0 ? (
          <p className="py-10 text-center text-[11px] text-muted">{t("treemapEmpty")}</p>
        ) : (
          <svg
            width={width}
            height={height}
            viewBox={`0 0 ${width} ${height}`}
            role="group"
            aria-label={t("treemapAria")}
            className="block max-w-full"
          >
            {(layout.children ?? []).map((group) => {
              const color = TIER_COLORS[group.data.name] ?? OTHER_COLOR;
              return (
                <g key={group.data.name}>
                  <rect
                    x={group.x0}
                    y={group.y0}
                    width={group.x1 - group.x0}
                    height={group.y1 - group.y0}
                    rx={8}
                    fill="var(--panel-2)"
                    stroke="var(--border-soft)"
                  />
                  <text
                    x={group.x0 + 8}
                    y={group.y0 + 12}
                    className="fill-muted text-[9px] font-semibold uppercase tracking-[0.12em]"
                    aria-hidden="true"
                  >
                    <tspan fill={color}>■ </tspan>
                    {tierLabel(group.data.tier)}
                  </text>
                  {(group.children ?? []).map((leaf) => {
                    const share = leaf.data.share;
                    if (!share) return null;
                    const w = leaf.x1 - leaf.x0;
                    const h = leaf.y1 - leaf.y0;
                    const isActive = active === share.supplier_id;
                    const open = () => router.push(`/risks?supplier=${share.supplier_id}`);
                    const showName = w > 70 && h > 30;
                    const showValue = w > 54 && h > 46;
                    return (
                      <g
                        key={share.supplier_id}
                        role="link"
                        tabIndex={0}
                        aria-label={describe(share)}
                        className="cursor-pointer outline-none"
                        onClick={open}
                        onKeyDown={(event) => {
                          if (event.key === "Enter" || event.key === " ") {
                            event.preventDefault();
                            open();
                          }
                        }}
                        onMouseEnter={() => setActive(share.supplier_id)}
                        onMouseLeave={() => setActive(null)}
                        onFocus={() => setActive(share.supplier_id)}
                        onBlur={() => setActive(null)}
                      >
                        <title>{describe(share)}</title>
                        <rect
                          x={leaf.x0}
                          y={leaf.y0}
                          width={w}
                          height={h}
                          rx={6}
                          fill={color}
                          fillOpacity={isActive ? 0.34 : 0.2}
                          stroke={isActive ? "var(--foreground)" : color}
                          strokeOpacity={isActive ? 0.9 : 0.55}
                          strokeWidth={isActive ? 2 : 1}
                        />
                        {showName ? (
                          <foreignObject
                            x={leaf.x0 + 6}
                            y={leaf.y0 + 5}
                            width={Math.max(0, w - 12)}
                            height={Math.max(0, h - 10)}
                            aria-hidden="true"
                          >
                            <div className="flex h-full flex-col justify-between overflow-hidden">
                              <p className="line-clamp-2 text-[10.5px] font-medium leading-tight text-slate-100">
                                {share.name}
                              </p>
                              {showValue ? (
                                <p className="font-mono text-[10px] text-slate-300">
                                  {pct(share.share)} · {share.total_score.toFixed(0)}
                                </p>
                              ) : null}
                            </div>
                          </foreignObject>
                        ) : null}
                      </g>
                    );
                  })}
                </g>
              );
            })}
          </svg>
        )}
      </div>

      <table className="sr-only">
        <caption>{t("treemapAria")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("supplier")}</th>
            <th scope="col">{t("tier", { tier: "" }).trim()}</th>
            <th scope="col">{t("score")}</th>
            <th scope="col">{t("share")}</th>
            <th scope="col">{t("openRisks")}</th>
          </tr>
        </thead>
        <tbody>
          {shares.map((share) => (
            <tr key={share.supplier_id}>
              <th scope="row">{share.name}</th>
              <td>{share.tier ?? "?"}</td>
              <td>{share.total_score.toFixed(1)}</td>
              <td>{pct(share.share)}</td>
              <td>{share.open_risks}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
