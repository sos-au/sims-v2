/** Date-range presets shared by the Sevadar Attendance screen and the
 * attendance tab on a sevadar profile.
 *
 * Both screens offer the same choices, so the ranges they resolve to live in
 * one place rather than being defined twice and drifting apart.
 */
import type * as React from "react";

import { getTodayIsoDate } from "@/lib/utils";

export type Preset = "today" | "week" | "month" | "year" | "all" | "custom";

export const PRESETS: { key: Preset; label: string }[] = [
  { key: "today", label: "Today" },
  { key: "week", label: "This week" },
  { key: "month", label: "This month" },
  { key: "year", label: "This year" },
  { key: "all", label: "All time" },
  { key: "custom", label: "Date range" },
];

export const dateInputStyle: React.CSSProperties = {
  height: 34,
  padding: "0 10px",
  borderRadius: 9,
  border: "1px solid var(--line)",
  background: "var(--surface)",
  fontSize: 13,
  color: "var(--ink)",
};

export const ymdUtc = (d: Date) =>
  `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`;

/** Resolve a preset to an inclusive range, or nulls for an open end.
 *
 * "Today" is the centre's day, not the browser's, so a late-evening session
 * does not fall outside "this week" for an operator in another timezone.
 */
export function presetRange(
  p: Preset,
  from: string,
  to: string,
  timeZone?: string,
): { from: string | null; to: string | null } {
  const today = getTodayIsoDate(timeZone);
  const now = new Date(`${today}T00:00:00Z`);
  if (p === "custom") return { from: from || null, to: to || null };
  if (p === "today") return { from: today, to: today };
  if (p === "all") return { from: null, to: null };
  if (p === "week") {
    const daysSinceMonday = (now.getUTCDay() + 6) % 7;
    const monday = new Date(now);
    monday.setUTCDate(now.getUTCDate() - daysSinceMonday);
    return { from: ymdUtc(monday), to: today };
  }
  if (p === "month")
    return {
      from: ymdUtc(
        new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 1)),
      ),
      to: today,
    };
  return { from: `${now.getUTCFullYear()}-01-01`, to: today }; // year
}
