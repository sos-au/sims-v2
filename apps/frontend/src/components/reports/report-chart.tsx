"use client";

/**
 * ReportChart — renders a query run result as a table, bar, line or pie
 * chart using the Field Sheet chart palette (Custom Reports redesign).
 *
 * Multi-series: every numeric column after the first label column becomes its
 * own series — grouped bars, separate lines, or concentric donut rings.
 */

import * as React from "react";
import type { ChartType, QueryRunResult } from "@/lib/reports-dashboard-api";

/** Label colours within a single-series chart (slices, bars, dots). */
export const CHART_PALETTE = [
  "#2a7f88",
  "#56679f",
  "#174b57",
  "#8fbcc0",
  "#a9b3d6",
  "#c9dadd",
] as const;

/**
 * One strong accent per series — well-separated on the colour wheel so that
 * bar groups, line polylines and pie rings are immediately distinguishable.
 */
const SERIES_PALETTE = [
  "#2a7f88", // teal   (series 0)
  "#d4622a", // orange (series 1 — opposite side of the wheel)
  "#7c3d8c", // violet (series 2)
  "#3d8c4e", // green  (series 3)
] as const;

/**
 * Per-ring label palettes for the pie donut.  Each ring uses its own colour
 * family so concentric rings are never confused with each other.
 * Ring 0 → teal/blue, ring 1 → amber/orange, ring 2 → violet, ring 3 → green.
 */
const PIE_RING_PALETTES: readonly string[][] = [
  ["#174b57", "#2a7f88", "#3fa8b4", "#8fbcc0", "#c9dadd", "#e0f0f2"], // teal
  ["#7a2a0a", "#c75d2a", "#e07b39", "#f0a46a", "#f7c99a", "#fde8d0"], // orange
  ["#3d1248", "#7c3d8c", "#a35cb5", "#c490d1", "#dfc3e8", "#f0e3f5"], // violet
  ["#1a4d25", "#2d7d3a", "#4fa660", "#8fcf9a", "#c0e8c8", "#e0f5e4"], // green
];

const CHART_INVALID_MESSAGE =
  "Charts need a label column and a number column. Group the rows, or show as a table.";

interface Props {
  result: QueryRunResult;
  chartType?: ChartType;
  /** Cap the rows rendered (editor preview 100, cards 50, dashboards 5000). */
  maxRows?: number;
}

// ---------------------------------------------------------------------------
// Data helpers
// ---------------------------------------------------------------------------

function toNum(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string" && value.trim() !== "") {
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

function isNumericColumn(rows: unknown[][], col: number): boolean {
  let seen = false;
  for (const row of rows) {
    const v = row[col];
    if (v === null || v === undefined) continue;
    if (toNum(v) === null) return false;
    seen = true;
  }
  return seen;
}

interface ChartSeriesData {
  labels: string[];
  series: { name: string; values: (number | null)[] }[];
}

/**
 * Build multi-series data from the result.
 * Column 0 → label axis. Every numeric column after that → one series each.
 * Non-numeric columns beyond index 0 are skipped silently.
 */
function chartSeries(
  columns: string[],
  rows: unknown[][],
): ChartSeriesData | null {
  if (columns.length < 2 || rows.length === 0) return null;
  const numericCols = columns
    .map((name, i) => ({ name, i }))
    .filter(({ i }) => i > 0 && isNumericColumn(rows, i));
  if (numericCols.length === 0) return null;
  return {
    labels: rows.map((row) =>
      row[0] === null || row[0] === undefined ? "" : String(row[0]),
    ),
    series: numericCols.map(({ name, i }) => ({
      name,
      values: rows.map((row) => toNum(row[i])),
    })),
  };
}

function fmt(value: number): string {
  return value.toLocaleString("en-AU");
}

// ---------------------------------------------------------------------------
// Shared legend
// ---------------------------------------------------------------------------

function ChartLegend({ series }: { series: ChartSeriesData["series"] }) {
  if (series.length <= 1) return null;
  return (
    <div className="rpt-chart-legend">
      {series.map((s, i) => (
        <span key={i} className="rpt-legend-item">
          <span
            className="rpt-legend-swatch"
            style={{ background: SERIES_PALETTE[i % SERIES_PALETTE.length] }}
            aria-hidden="true"
          />
          {s.name}
        </span>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Table
// ---------------------------------------------------------------------------

function ResultTable({
  columns,
  rows,
}: {
  columns: string[];
  rows: unknown[][];
}) {
  const numeric = columns.map((_, j) => isNumericColumn(rows, j));
  return (
    <div className="rpt-table-wrap">
      <table className="rpt-table">
        <thead>
          <tr>
            {columns.map((col, j) => (
              <th key={j} className={numeric[j] ? "rpt-num" : undefined}>
                {col}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {columns.map((_, j) => {
                const cell = row[j];
                return (
                  <td
                    key={j}
                    className={[
                      numeric[j] ? "rpt-num" : "",
                      j === 0 ? "rpt-first" : "",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                  >
                    {cell === null || cell === undefined ? (
                      <span
                        style={{
                          fontStyle: "italic",
                          color: "var(--field-ink-soft)",
                        }}
                      >
                        null
                      </span>
                    ) : (
                      String(cell)
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Bar — grouped bars when multiple series
// ---------------------------------------------------------------------------

function BarChart({ columns, rows }: { columns: string[]; rows: unknown[][] }) {
  const data = chartSeries(columns, rows);
  if (!data)
    return <div className="rpt-chart-invalid">{CHART_INVALID_MESSAGE}</div>;

  const { labels, series } = data;
  const shown = labels.slice(0, 12);
  const allValues = series.flatMap((s) =>
    s.values.slice(0, 12).filter((v): v is number => v !== null),
  );
  const max = Math.max(...allValues, 0);
  const multi = series.length > 1;

  const caption =
    series.length === 1
      ? `${series[0].name} by ${columns[0]}`
      : `${columns[0]}`;

  return (
    <div>
      <div className="rpt-chart-caption">{caption}</div>
      <ChartLegend series={series} />
      <div className="rpt-bars">
        {shown.map((label, i) => (
          <div key={i} className={multi ? "rpt-bar-group" : "rpt-bar-row"}>
            <span
              className={multi ? "rpt-bar-group-label" : "rpt-bar-label"}
              title={label}
            >
              {label}
            </span>
            {series.map((s, si) => {
              const val = s.values[i] ?? 0;
              const color = multi
                ? SERIES_PALETTE[si % SERIES_PALETTE.length]
                : CHART_PALETTE[i % CHART_PALETTE.length];
              return (
                <div key={si} className="rpt-bar-row rpt-bar-sub">
                  {multi && (
                    <span
                      className="rpt-bar-series-label"
                      style={{ color }}
                      title={s.name}
                    >
                      {s.name}
                    </span>
                  )}
                  <div className="rpt-bar-track">
                    <div
                      className="rpt-bar-fill"
                      style={{
                        width: max > 0 ? `${((val ?? 0) / max) * 100}%` : 0,
                        background: color,
                      }}
                    />
                  </div>
                  <span className="rpt-bar-value">{fmt(val ?? 0)}</span>
                </div>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Line — one polyline per series
// ---------------------------------------------------------------------------

const MONTHS = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
];

function shortLabel(label: string): string {
  const m = /^(\d{4})-(\d{2})/.exec(label);
  if (m) return MONTHS[Number(m[2]) - 1] ?? label;
  return label;
}

function niceCeil(value: number): number {
  if (value <= 0) return 1;
  const pow = Math.pow(10, Math.floor(Math.log10(value)));
  const unit = value / pow;
  const nice = unit <= 1 ? 1 : unit <= 2 ? 2 : unit <= 5 ? 5 : 10;
  return nice * pow;
}

function LineChart({
  columns,
  rows,
}: {
  columns: string[];
  rows: unknown[][];
}) {
  const data = chartSeries(columns, rows);
  if (!data)
    return <div className="rpt-chart-invalid">{CHART_INVALID_MESSAGE}</div>;

  const { labels, series } = data;

  const W = 640;
  const H = 190;
  const PAD_L = 46;
  const PAD_R = 10;
  const PAD_T = 10;
  const PLOT_H = 150;
  const plotW = W - PAD_L - PAD_R;

  const allValues = series.flatMap((s) =>
    s.values.filter((v): v is number => v !== null),
  );
  const yMax = niceCeil(Math.max(...allValues, 0));

  const x = (i: number) => PAD_L + (i / Math.max(labels.length - 1, 1)) * plotW;
  const y = (v: number) => PAD_T + PLOT_H - (v / yMax) * PLOT_H;

  const labelIdx =
    labels.length <= 6
      ? labels.map((_, i) => i)
      : Array.from({ length: 5 }, (_, k) =>
          Math.round((k * (labels.length - 1)) / 4),
        );

  const caption =
    series.length === 1 ? `${series[0].name} by ${columns[0]}` : columns[0];

  return (
    <div>
      <div className="rpt-chart-caption">{caption}</div>
      <ChartLegend series={series} />
      <svg
        viewBox={`0 0 ${W} ${H}`}
        style={{ display: "block", width: "100%", height: "auto" }}
        role="img"
        aria-label={caption}
      >
        {[0, 0.5, 1].map((frac) => (
          <g key={frac}>
            <line
              x1={PAD_L}
              x2={W - PAD_R}
              y1={y(yMax * frac)}
              y2={y(yMax * frac)}
              stroke="#c9dadd"
              strokeWidth={1}
              strokeDasharray={frac === 0 ? undefined : "4 4"}
            />
            <text
              x={PAD_L - 8}
              y={y(yMax * frac) + 4}
              textAnchor="end"
              fontSize={11}
              fill="#4e6873"
            >
              {fmt(yMax * frac)}
            </text>
          </g>
        ))}
        {series.map((s, si) => {
          const color = SERIES_PALETTE[si % SERIES_PALETTE.length];
          const pts = s.values
            .map((v, i) => (v !== null ? `${x(i)},${y(v)}` : null))
            .filter(Boolean)
            .join(" ");
          return (
            <g key={si}>
              <polyline
                points={pts}
                fill="none"
                stroke={color}
                strokeWidth={2}
                strokeLinejoin="round"
                strokeLinecap="round"
              />
              {s.values.map(
                (v, i) =>
                  v !== null && (
                    <circle
                      key={i}
                      cx={x(i)}
                      cy={y(v)}
                      r={4.5}
                      fill="#fff"
                      stroke={color}
                      strokeWidth={2}
                    >
                      <title>{`${labels[i]}: ${fmt(v)}`}</title>
                    </circle>
                  ),
              )}
            </g>
          );
        })}
        {labelIdx.map((i) => (
          <text
            key={i}
            x={x(i)}
            y={PAD_T + PLOT_H + 20}
            textAnchor="middle"
            fontSize={11}
            fill="#4e6873"
          >
            {shortLabel(labels[i])}
          </text>
        ))}
      </svg>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Pie — concentric donut rings, one ring per numeric column
// ---------------------------------------------------------------------------

function PieChart({ columns, rows }: { columns: string[]; rows: unknown[][] }) {
  const data = chartSeries(columns, rows);
  if (!data)
    return <div className="rpt-chart-invalid">{CHART_INVALID_MESSAGE}</div>;

  const { labels, series } = data;
  const n = Math.min(series.length, 4); // cap at 4 rings to stay legible
  const visibleSeries = series.slice(0, n);

  // Ring geometry: outermost ring first, shrinking inward.
  const SW = n === 1 ? 28 : 18; // stroke width per ring
  const GAP = 4;
  const OUTER_R = 76 - SW / 2 - 2;
  const rings = Array.from({ length: n }, (_, i) => ({
    r: OUTER_R - i * (SW + GAP),
    s: visibleSeries[i],
    seriesIdx: i,
  })).filter((ring) => ring.r > 0);

  const SVG_SIZE = 160;
  const CX = SVG_SIZE / 2;
  const CY = SVG_SIZE / 2;

  // Total of all values across all visible series (for centre display)
  const grandTotal = visibleSeries.reduce<number>(
    (sum, s) => sum + s.values.reduce<number>((a, v) => a + (v ?? 0), 0),
    0,
  );

  return (
    <div className="rpt-pie">
      <svg
        width={SVG_SIZE}
        height={SVG_SIZE}
        viewBox={`0 0 ${SVG_SIZE} ${SVG_SIZE}`}
        role="img"
        aria-label={columns[0]}
      >
        <g transform={`rotate(-90 ${CX} ${CY})`}>
          {rings.map(({ r, s, seriesIdx }) => {
            const total = s.values.reduce<number>(
              (a, v) => a + Math.max(v ?? 0, 0),
              0,
            );
            if (total === 0) return null;
            const C = 2 * Math.PI * r;
            const ringPalette =
              PIE_RING_PALETTES[seriesIdx % PIE_RING_PALETTES.length];
            let offset = 0;
            return s.values.map((v, i) => {
              const val = Math.max(v ?? 0, 0);
              const frac = val / total;
              const dashOffset = -offset;
              offset += frac * C;
              const color = ringPalette[i % ringPalette.length];
              return (
                <circle
                  key={`${s.name}-${i}`}
                  cx={CX}
                  cy={CY}
                  r={r}
                  fill="none"
                  stroke={color}
                  strokeWidth={SW}
                  strokeDasharray={`${Math.max(frac * C - 1.5, 0)} ${C}`}
                  strokeDashoffset={dashOffset}
                >
                  <title>{`${s.name} · ${labels[i]}: ${fmt(val)} (${Math.round(frac * 100)}%)`}</title>
                </circle>
              );
            });
          })}
        </g>
        {/* Series labels inside rings (only for multi-series) */}
        {n > 1 &&
          rings.map(({ r, s, seriesIdx }) => (
            <text
              key={seriesIdx}
              x={CX - r - SW / 2 - 2}
              y={CY + 4}
              textAnchor="end"
              fontSize={9}
              fill="#4e6873"
            >
              {s.name.length > 8 ? s.name.slice(0, 7) + "…" : s.name}
            </text>
          ))}
        <text
          x={CX}
          y={CY - 6}
          textAnchor="middle"
          fontSize={n > 1 ? 14 : 22}
          fontWeight={800}
          fill="#1c3039"
        >
          {fmt(grandTotal)}
        </text>
        <text
          x={CX}
          y={CY + 10}
          textAnchor="middle"
          fontSize={11.5}
          fill="#4e6873"
        >
          total
        </text>
      </svg>
      <div className="rpt-pie-legend">
        {/* For multi-series: show series headers + per-label rows */}
        {n > 1
          ? visibleSeries.map((s, si) => {
              const ringPalette =
                PIE_RING_PALETTES[si % PIE_RING_PALETTES.length];
              const total = s.values.reduce<number>(
                (a, v) => a + Math.max(v ?? 0, 0),
                0,
              );
              return (
                <div key={si} className="rpt-pie-series-group">
                  <div className="rpt-pie-series-name">{s.name}</div>
                  {labels.map((label, i) => {
                    const val = Math.max(s.values[i] ?? 0, 0);
                    const frac = total > 0 ? val / total : 0;
                    const color = ringPalette[i % ringPalette.length];
                    return (
                      <div key={i} className="rpt-pie-row">
                        <span
                          className="rpt-pie-swatch"
                          style={{ background: color }}
                          aria-hidden="true"
                        />
                        <span className="rpt-ellipsis">{label}</span>
                        <span className="rpt-pie-value">{fmt(val)}</span>
                        <span className="rpt-pie-pct">
                          {Math.round(frac * 100)}%
                        </span>
                      </div>
                    );
                  })}
                </div>
              );
            })
          : // Single series: original flat legend
            labels.map((label, i) => {
              const s0 = visibleSeries[0];
              const val = Math.max(s0?.values[i] ?? 0, 0);
              const total =
                s0?.values.reduce<number>(
                  (a, v) => a + Math.max(v ?? 0, 0),
                  0,
                ) ?? 0;
              const frac = total > 0 ? val / total : 0;
              const color = CHART_PALETTE[i % CHART_PALETTE.length];
              return (
                <div key={i} className="rpt-pie-row">
                  <span
                    className="rpt-pie-swatch"
                    style={{ background: color }}
                    aria-hidden="true"
                  />
                  <span className="rpt-ellipsis">{label}</span>
                  <span className="rpt-pie-value">{fmt(val)}</span>
                  <span className="rpt-pie-pct">{Math.round(frac * 100)}%</span>
                </div>
              );
            })}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Exported renderer
// ---------------------------------------------------------------------------

export function ReportChart({
  result,
  chartType = "table",
  maxRows = 100,
}: Props) {
  const rows = result.rows.slice(0, maxRows);
  const capped = result.row_count > rows.length;

  if (result.rows.length === 0) {
    return <div className="rpt-chart-invalid">No rows returned.</div>;
  }

  return (
    <div>
      {chartType === "bar" && <BarChart columns={result.columns} rows={rows} />}
      {chartType === "line" && (
        <LineChart columns={result.columns} rows={rows} />
      )}
      {chartType === "pie" && <PieChart columns={result.columns} rows={rows} />}
      {(chartType === "table" || !chartType) && (
        <ResultTable columns={result.columns} rows={rows} />
      )}
      {capped && (
        <div className="rpt-table-cap">
          Showing {rows.length.toLocaleString()} of{" "}
          {result.row_count.toLocaleString()} rows
        </div>
      )}
    </div>
  );
}
