"use client";

import { scaleBand, scaleSequential } from "d3-scale";
import { interpolateOrRd } from "d3-scale-chromatic";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import * as React from "react";

import { SectionHeading } from "@/components/common/page-header";
import type { HeatmapCell } from "@/lib/api/types";
import { useElementWidth } from "@/lib/use-element-width";

export const SEVERITIES = ["critical", "high", "medium", "low"] as const;
export const LIKELIHOODS = ["rare", "unlikely", "possible", "likely"] as const;

type Severity = (typeof SEVERITIES)[number];
type Likelihood = (typeof LIKELIHOODS)[number];

export interface GridCell {
  severity: Severity;
  likelihood: Likelihood;
  count: number;
  open: number;
}

/** Fill the 4 x 4 grid from the warehouse cells; missing combinations are zero. */
export function buildGrid(cells: HeatmapCell[]): GridCell[] {
  const lookup = new Map(cells.map((cell) => [`${cell.severity}|${cell.likelihood}`, cell]));
  return SEVERITIES.flatMap((severity) =>
    LIKELIHOODS.map((likelihood) => {
      const cell = lookup.get(`${severity}|${likelihood}`);
      return {
        severity,
        likelihood,
        count: cell?.risk_count ?? 0,
        open: cell?.open_count ?? 0,
      };
    }),
  );
}

export function riskListHref(cell: Pick<GridCell, "severity" | "likelihood">) {
  return `/risks?severity=${cell.severity}&likelihood=${cell.likelihood}`;
}

/** Light ink on dark fills, dark ink on light fills (relative luminance of an rgb() string). */
function inkFor(fill: string) {
  const [r, g, b] = (fill.match(/\d+/g) ?? ["0", "0", "0"]).map(Number);
  const lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
  return lum > 0.55 ? "#1c1110" : "#fff7ed";
}

const MARGIN = { top: 8, right: 8, bottom: 40, left: 78 };

export function RiskHeatmap({ cells }: { cells: HeatmapCell[] }) {
  const t = useTranslations("insights");
  const router = useRouter();
  const [ref, width] = useElementWidth<HTMLDivElement>();
  const [active, setActive] = React.useState<string | null>(null);

  const grid = React.useMemo(() => buildGrid(cells), [cells]);
  const max = Math.max(1, ...grid.map((cell) => cell.count));
  const total = grid.reduce((sum, cell) => sum + cell.count, 0);

  const innerWidth = width - MARGIN.left - MARGIN.right;
  const cellHeight = Math.min(64, Math.max(40, innerWidth / 6));
  const innerHeight = cellHeight * SEVERITIES.length;
  const height = innerHeight + MARGIN.top + MARGIN.bottom;

  const x = scaleBand<Likelihood>().domain(LIKELIHOODS).range([0, innerWidth]).paddingInner(0.06);
  const y = scaleBand<Severity>().domain(SEVERITIES).range([0, innerHeight]).paddingInner(0.08);
  // Sequential single-family ramp; start at 0.2 so a one-risk cell is not near-white.
  const color = scaleSequential((v: number) => interpolateOrRd(0.2 + 0.8 * v)).domain([0, max]);

  const sevLabel = (s: Severity) => t(`severity_${s}`);
  const likLabel = (l: Likelihood) => t(`likelihood_${l}`);
  const cellLabel = (cell: GridCell) =>
    t("cellLabel", {
      severity: sevLabel(cell.severity),
      likelihood: likLabel(cell.likelihood),
      count: cell.count,
      open: cell.open,
    });

  const legendStops = Array.from({ length: 6 }, (_, i) => i / 5);

  return (
    <div className="panel flex h-full flex-col p-5">
      <SectionHeading title={t("heatmapTitle")} description={t("heatmapSub")} />
      <div ref={ref} className="mt-4 w-full">
        {total === 0 ? (
          <p className="py-10 text-center text-[11px] text-muted">{t("empty")}</p>
        ) : (
          <svg
            width={width}
            height={height}
            viewBox={`0 0 ${width} ${height}`}
            role="group"
            aria-label={t("heatmapAria")}
            className="block max-w-full"
          >
            <g transform={`translate(${MARGIN.left},${MARGIN.top})`}>
              {SEVERITIES.map((severity) => (
                <text
                  key={severity}
                  x={-10}
                  y={(y(severity) ?? 0) + y.bandwidth() / 2}
                  textAnchor="end"
                  dominantBaseline="middle"
                  className="fill-muted text-[10px]"
                  aria-hidden="true"
                >
                  {sevLabel(severity)}
                </text>
              ))}
              {LIKELIHOODS.map((likelihood) => (
                <text
                  key={likelihood}
                  x={(x(likelihood) ?? 0) + x.bandwidth() / 2}
                  y={innerHeight + 16}
                  textAnchor="middle"
                  className="fill-muted text-[10px]"
                  aria-hidden="true"
                >
                  {likLabel(likelihood)}
                </text>
              ))}
              <text
                x={innerWidth / 2}
                y={innerHeight + 34}
                textAnchor="middle"
                className="fill-muted-2 text-[9px] uppercase tracking-[0.14em]"
                aria-hidden="true"
              >
                {t("likelihoodAxis")} →
              </text>
              <text
                transform={`translate(${-MARGIN.left + 10},${innerHeight / 2}) rotate(-90)`}
                textAnchor="middle"
                className="fill-muted-2 text-[9px] uppercase tracking-[0.14em]"
                aria-hidden="true"
              >
                {t("severityAxis")} →
              </text>

              {grid.map((cell) => {
                const key = `${cell.severity}|${cell.likelihood}`;
                const cx = x(cell.likelihood) ?? 0;
                const cy = y(cell.severity) ?? 0;
                const empty = cell.count === 0;
                const fill = empty ? "var(--panel-3)" : color(cell.count);
                const isActive = active === key;
                const open = () => router.push(riskListHref(cell));
                return (
                  <g
                    key={key}
                    role={empty ? "img" : "link"}
                    tabIndex={empty ? -1 : 0}
                    aria-label={empty ? cellLabel(cell) : `${cellLabel(cell)}. ${t("cellOpen")}`}
                    className={empty ? undefined : "cursor-pointer outline-none"}
                    onClick={empty ? undefined : open}
                    onKeyDown={
                      empty
                        ? undefined
                        : (event) => {
                            if (event.key === "Enter" || event.key === " ") {
                              event.preventDefault();
                              open();
                            }
                          }
                    }
                    onMouseEnter={() => setActive(key)}
                    onMouseLeave={() => setActive((current) => (current === key ? null : current))}
                    onFocus={() => setActive(key)}
                    onBlur={() => setActive(null)}
                  >
                    <title>{cellLabel(cell)}</title>
                    <rect
                      x={cx}
                      y={cy}
                      width={x.bandwidth()}
                      height={y.bandwidth()}
                      rx={6}
                      fill={fill}
                      stroke={isActive && !empty ? "var(--accent)" : "var(--border-soft)"}
                      strokeWidth={isActive && !empty ? 2 : 1}
                      strokeDasharray={empty ? "3 3" : undefined}
                    />
                    <text
                      x={cx + x.bandwidth() / 2}
                      y={cy + y.bandwidth() / 2}
                      textAnchor="middle"
                      dominantBaseline="middle"
                      fill={empty ? "var(--muted-2)" : inkFor(String(fill))}
                      className="font-mono text-[13px] font-semibold"
                      aria-hidden="true"
                    >
                      {cell.count}
                    </text>
                  </g>
                );
              })}
            </g>
          </svg>
        )}
      </div>

      {total > 0 ? (
        <div className="mt-3 flex items-center gap-2 text-[9px] text-muted-2" aria-hidden="true">
          <span>{t("fewer")}</span>
          <span
            className="h-2 w-28 rounded-full"
            style={{
              background: `linear-gradient(to right, ${legendStops
                .map((stop) => color(stop * max))
                .join(", ")})`,
            }}
          />
          <span>{t("more")}</span>
        </div>
      ) : null}

      <table className="sr-only">
        <caption>{t("tableCaption")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("severityAxis")}</th>
            {LIKELIHOODS.map((likelihood) => (
              <th key={likelihood} scope="col">
                {likLabel(likelihood)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {SEVERITIES.map((severity) => (
            <tr key={severity}>
              <th scope="row">{sevLabel(severity)}</th>
              {LIKELIHOODS.map((likelihood) => {
                const cell = grid.find(
                  (item) => item.severity === severity && item.likelihood === likelihood,
                );
                return <td key={likelihood}>{cell?.count ?? 0}</td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
