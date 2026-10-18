"use client";

import * as React from "react";
import { getTodayIsoDate } from "@/lib/utils";

const DEFAULT_MIN_YEAR = 1900;

type BirthYearSelectProps = {
  value: number | null | undefined;
  onChange: (value: number | null) => void;
  timeZone?: string;
  minYear?: number;
  style?: React.CSSProperties;
};

export function BirthYearSelect({
  value,
  onChange,
  timeZone,
  minYear = DEFAULT_MIN_YEAR,
  style,
}: BirthYearSelectProps) {
  const currentYear = Number(getTodayIsoDate(timeZone).slice(0, 4));
  const years = Array.from(
    { length: Math.max(0, currentYear - minYear + 1) },
    (_, index) => currentYear - index,
  );

  if (value != null && !years.includes(value)) {
    years.push(value);
    years.sort((a, b) => b - a);
  }

  return (
    <select
      aria-label="Birth year"
      style={style}
      value={value ?? ""}
      onChange={(event) =>
        onChange(event.target.value ? Number(event.target.value) : null)
      }
    >
      <option value="">Select year</option>
      {years.map((year) => (
        <option key={year} value={year}>
          {year}
        </option>
      ))}
    </select>
  );
}
