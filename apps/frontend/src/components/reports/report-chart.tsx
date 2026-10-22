"use client";

/**
 * ReportChart — renders a query run result as a table, bar, line or pie
 * chart using the Field Sheet chart palette (Custom Reports redesign).
 * Replaces the old ASCII/`var(--accent)` renderer.
 */

import * as React from "react";
import type { ChartType, QueryRunResult } from "@/lib/reports-dashboard-api";

export const CHART_PALETTE = [
  "#2a7f88",
  "#56679f",
  "#174b57",
  "#8fbcc0",
  "#a9b3d6",
  "#c9dadd",
] as const;

const CHART_INVALID_MESSAGE =
  "Charts need a label column and a number column. Group the rows, or show as a table.";

interface Props {
  result: QueryRunResult;
  chartType?: ChartType;
  /** Cap the rows rendered (editor preview 100, cards 50, dashboards 5000). */
  maxRows?: number;
}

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

/** label/value pairs for chart types, or null when the result can't chart. */
function chartPairs(
  columns: string[],
  rows: unknown[][],
): { label: string; value: number }[] | null {
  if (columns.length < 2 || rows.length === 0) return null;
  if (!isNumericColumn(rows, 1)) return null;
  return rows.map((row) => ({
    label: row[0] === null || row[0] === undefined ? "" : String(row[0]),
    value: toNum(row[1]) ?? 0,
  }));
}

function fmt(value: number): string {
  return value.toLocaleString("en-AU");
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
// Bar
// ---------------------------------------------------------------------------

function BarChart({ columns, rows }: { columns: string[]; rows: unknown[][] }) {
  const pairs = chartPairs(columns, rows);
  if (!pairs)
    return <div className="rpt-chart-invalid">{CHART_INVALID_MESSAGE}</div>;
  const shown = pairs.slice(0, 12);
  const max = Math.max(...shown.map((p) => p.value), 0);
  return (
    <div>
      <div className="rpt-chart-caption">
        {columns[1]} by {columns[0]}
      </div>
      <div className="rpt-bars">
        {shown.map((p, i) => (
          <div key={i} className="rpt-bar-row">
            <span className="rpt-bar-label" title={p.label}>
              {p.label}
            </span>
            <div className="rpt-bar-track">
              <div
                className="rpt-bar-fill"
                style={{ width: max > 0 ? `${(p.value / max) * 100}%` : 0 }}
              />
            </div>
            <span className="rpt-bar-value">{fmt(p.value)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Line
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
  const pairs = chartPairs(columns, rows);
  if (!pairs)
    return <div className="rpt-chart-invalid">{CHART_INVALID_MESSAGE}</div>;

  const W = 640;
  const H = 190;
  const PAD_L = 46;
  const PAD_R = 10;
  const PAD_T = 10;
  const PLOT_H = 150;
  const plotW = W - PAD_L - PAD_R;
  const yMax = niceCeil(Math.max(...pairs.map((p) => p.value)));
  const x = (i: number) => PAD_L + (i / Math.max(pairs.length - 1, 1)) * plotW;
  const y = (v: number) => PAD_T + PLOT_H - (v / yMax) * PLOT_H;
  const points = pairs.map((p, i) => `${x(i)},${y(p.value)}`).join(" ");

  const labelIdx =
    pairs.length <= 6
      ? pairs.map((_, i) => i)
      : Array.from({ length: 5 }, (_, k) =>
          Math.round((k * (pairs.length - 1)) / 4),
        );

  return (
    <div>
      <div className="rpt-chart-caption">
        {columns[1]} by {columns[0]}
      </div>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        style={{ display: "block", width: "100%", height: "auto" }}
        role="img"
        aria-label={`${columns[1]} by ${columns[0]}`}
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
        <polyline
          points={points}
          fill="none"
          stroke="#2a7f88"
          strokeWidth={2}
          strokeLinejoin="round"
          strokeLinecap="round"
        />
        {pairs.map((p, i) => (
          <circle
            key={i}
            cx={x(i)}
            cy={y(p.value)}
            r={4.5}
            fill="#fff"
            stroke="#2a7f88"
            strokeWidth={2}
          >
            <title>{`${p.label}: ${fmt(p.value)}`}</title>
          </circle>
        ))}
        {labelIdx.map((i) => (
          <text
            key={i}
            x={x(i)}
            y={PAD_T + PLOT_H + 20}
            textAnchor="middle"
            fontSize={11}
            fill="#4e6873"
          >
            {shortLabel(pairs[i].label)}
          </text>
        ))}
      </svg>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Pie (donut)
// ---------------------------------------------------------------------------

function PieChart({ columns, rows }: { columns: string[]; rows: unknown[][] }) {
  const pairs = chartPairs(columns, rows);
  if (!pairs)
    return <div className="rpt-chart-invalid">{CHART_INVALID_MESSAGE}</div>;
  const slices = pairs.map((p) => ({ ...p, value: Math.max(0, p.value) }));
  const total = slices.reduce((s, p) => s + p.value, 0);
  if (total === 0)
    return <div className="rpt-chart-invalid">{CHART_INVALID_MESSAGE}</div>;

  const R = 56;
  const C = 2 * Math.PI * R;
  type Segment = {
    label: string;
    value: number;
    frac: number;
    offset: number;
    color: string;
  };
  const segments = slices.reduce<Segment[]>((acc, p, i) => {
    const prev = acc[acc.length - 1];
    const frac = p.value / total;
    return [
      ...acc,
      {
        ...p,
        frac,
        offset: prev ? prev.offset + prev.frac * C : 0,
        color: CHART_PALETTE[i % CHART_PALETTE.length],
      },
    ];
  }, []);

  return (
    <div className="rpt-pie">
      <svg
        width={160}
        height={160}
        viewBox="0 0 160 160"
        role="img"
        aria-label={columns[0]}
      >
        <g transform="rotate(-90 80 80)">
          {segments.map((s, i) => (
            <circle
              key={i}
              cx={80}
              cy={80}
              r={R}
              fill="none"
              stroke={s.color}
              strokeWidth={28}
              strokeDasharray={`${Math.max(s.frac * C - 1.5, 0)} ${C}`}
              strokeDashoffset={-s.offset}
            />
          ))}
        </g>
        <text
          x={80}
          y={78}
          textAnchor="middle"
          fontSize={22}
          fontWeight={800}
          fill="#1c3039"
        >
          {fmt(total)}
        </text>
        <text x={80} y={97} textAnchor="middle" fontSize={11.5} fill="#4e6873">
          total
        </text>
      </svg>
      <div className="rpt-pie-legend">
        {segments.map((s, i) => (
          <div key={i} className="rpt-pie-row">
            <span
              className="rpt-pie-swatch"
              style={{ background: s.color }}
              aria-hidden="true"
            />
            <span className="rpt-ellipsis">{s.label}</span>
            <span className="rpt-pie-value">{fmt(s.value)}</span>
            <span className="rpt-pie-pct">{Math.round(s.frac * 100)}%</span>
          </div>
        ))}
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
          Showing {rows.length} of {result.row_count} rows
        </div>
      )}
    </div>
  );
}
