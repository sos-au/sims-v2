"use client";

import { Icon } from "@/components/icon";
import type { ChartType } from "@/lib/reports-dashboard-api";

export const CHART_TYPE_OPTIONS: {
  value: ChartType;
  label: string;
  icon: string;
}[] = [
  { value: "table", label: "Table", icon: "table" },
  { value: "bar", label: "Bar", icon: "bar-chart-3" },
  { value: "line", label: "Line", icon: "line-chart" },
  { value: "pie", label: "Pie", icon: "pie-chart" },
];

export function chartTypeLabel(type: string): string {
  return CHART_TYPE_OPTIONS.find((o) => o.value === type)?.label ?? "Table";
}

export function chartTypeIcon(type: string): string {
  return CHART_TYPE_OPTIONS.find((o) => o.value === type)?.icon ?? "table";
}

/** Segmented chart-type control (Field Sheet `.seg`), labelled or icon-only. */
export function ChartTypeSeg({
  value,
  onChange,
  iconOnly = false,
  ariaLabel = "Chart type",
}: {
  value: ChartType;
  onChange: (type: ChartType) => void;
  iconOnly?: boolean;
  ariaLabel?: string;
}) {
  return (
    <div
      className={`seg rpt-seg${iconOnly ? " rpt-seg-icon" : ""}`}
      role="radiogroup"
      aria-label={ariaLabel}
    >
      {CHART_TYPE_OPTIONS.map((opt) => (
        <button
          key={opt.value}
          type="button"
          role="radio"
          aria-checked={value === opt.value}
          aria-label={opt.label}
          title={opt.label}
          className={value === opt.value ? "on" : undefined}
          onClick={() => onChange(opt.value)}
        >
          <Icon name={opt.icon} style={{ width: 15, height: 15 }} />
          {!iconOnly && <span>{opt.label}</span>}
        </button>
      ))}
    </div>
  );
}
