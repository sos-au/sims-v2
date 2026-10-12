"use client";

/**
 * Sevadar Attendance Report — Spec 10 RPT-01 (v1 Attendance Report parity).
 * Default filter row mirrors the design (search + date range); the richer
 * year/quarter/weekday filters the design doesn't have live behind
 * "More filters" instead of being dropped.
 */
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { feedback } from "@/lib/feedback";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { Avatar, Field, GenderTag, inputStyle } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import {
  downloadSevadarAttendanceCsv,
  useSevadarAttendanceReport,
} from "@/lib/attendance-report-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { formatDisplayDate } from "@/lib/utils";

const WEEKDAYS = [
  { value: "", label: "Any day" },
  { value: "1", label: "Monday" },
  { value: "2", label: "Tuesday" },
  { value: "3", label: "Wednesday" },
  { value: "4", label: "Thursday" },
  { value: "5", label: "Friday" },
  { value: "6", label: "Saturday" },
  { value: "7", label: "Sunday" },
] as const;

function firstOfMonth(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-01`;
}

function todayIso(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export default function SevadarAttendanceReportPage() {
  const router = useRouter();
  const { centre, centreId, isAllCentres } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("reports.attendance.read");

  const [search, setSearch] = React.useState("");
  const [dateFrom, setDateFrom] = React.useState(firstOfMonth);
  const [dateTo, setDateTo] = React.useState(todayIso);
  const [year, setYear] = React.useState("");
  const [quarter, setQuarter] = React.useState("");
  const [weekday, setWeekday] = React.useState("");
  const [weekendOnly, setWeekendOnly] = React.useState(false);
  const [moreOpen, setMoreOpen] = React.useState(false);
  const [exporting, setExporting] = React.useState(false);

  const filters = {
    centreId,
    allCentres: isAllCentres,
    search: search.trim() || null,
    dateFrom: dateFrom || null,
    dateTo: dateTo || null,
    year: year ? Number(year) : null,
    quarter: quarter ? Number(quarter) : null,
    weekday: weekendOnly ? null : weekday ? Number(weekday) : null,
    weekend: weekendOnly ? true : null,
  };

  const { data, isLoading, isError, refetch } = useSevadarAttendanceReport(
    filters,
    canRead,
  );

  async function onExport() {
    setExporting(true);
    try {
      await downloadSevadarAttendanceCsv(filters);
      feedback.success("Attendance report CSV downloaded");
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: "Could not export attendance report",
        description: "Check export permission or MFA, then try again.",
      });
    } finally {
      setExporting(false);
    }
  }

  function clearAllFilters() {
    setSearch("");
    setDateFrom(firstOfMonth());
    setDateTo(todayIso());
    setYear("");
    setQuarter("");
    setWeekday("");
    setWeekendOnly(false);
    setMoreOpen(false);
  }

  if (meLoading) {
    return <div className="page fade-in empty">Loading…</div>;
  }
  if (!canRead) {
    return (
      <div className="page fade-in">
        <p className="subtitle">
          You do not have permission to view the sevadar attendance report.
        </p>
        <Link className="btn btn-ghost btn-sm" href="/reports">
          <Icon name="chevLeft" style={{ width: 14, height: 14 }} /> Reports
        </Link>
      </div>
    );
  }

  const allRows = data?.rows ?? [];
  const rows = allRows;
  const summary = data?.summary;

  return (
    <div className="page page-wide fade-in">
      <div className="page-head">
        <div>
          <Link
            href="/reports"
            className="row"
            style={{ gap: 6, fontSize: 12.5, color: "var(--ink-mute)" }}
          >
            <Icon name="chevLeft" style={{ width: 14, height: 14 }} /> Reports
          </Link>
          <h1 className="title" style={{ marginTop: 8 }}>
            Sevadar attendance report
          </h1>
          <p className="subtitle">
            {centre?.name ?? "Centre"} — distinct attendance days per sevadar.
          </p>
        </div>
        <Can permission="reports.attendance.export" centreId={centreId}>
          <button
            type="button"
            className="btn btn-ghost"
            disabled={exporting || isLoading}
            onClick={() => void onExport()}
          >
            <Icon name="download" style={{ width: 14, height: 14 }} />
            {exporting ? "Exporting…" : "Download CSV"}
          </button>
        </Can>
      </div>

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="list-toolbar">
          <div className="searchbar list-toolbar-search">
            <Icon name="search" />
            <input
              placeholder="Search sevadar…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <span className="faint" style={{ fontSize: 12.5 }}>
            From
          </span>
          <input
            type="date"
            className="toolbar-select"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
          />
          <span className="faint" style={{ fontSize: 12.5 }}>
            To
          </span>
          <input
            type="date"
            className="toolbar-select"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
          />
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => setMoreOpen((v) => !v)}
          >
            More filters
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={clearAllFilters}
          >
            Clear All
          </button>
          <span className="muted list-toolbar-results">
            {summary
              ? `${rows.length.toLocaleString()} of ${summary.sevadar_count.toLocaleString()} results`
              : ""}
          </span>
        </div>

        {moreOpen && (
          <div
            className="filter-panel-grid"
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
              gap: 12,
              marginTop: 14,
              paddingTop: 14,
              borderTop: "1px solid var(--line-soft)",
            }}
          >
            <Field label="Year">
              <input
                type="number"
                style={inputStyle}
                placeholder="Optional"
                value={year}
                onChange={(e) => setYear(e.target.value)}
              />
            </Field>
            <Field label="Quarter">
              <select
                style={inputStyle}
                value={quarter}
                onChange={(e) => setQuarter(e.target.value)}
              >
                <option value="">Any</option>
                <option value="1">Q1</option>
                <option value="2">Q2</option>
                <option value="3">Q3</option>
                <option value="4">Q4</option>
              </select>
            </Field>
            <Field label="Weekday">
              <select
                style={inputStyle}
                value={weekday}
                disabled={weekendOnly}
                onChange={(e) => setWeekday(e.target.value)}
              >
                {WEEKDAYS.map((d) => (
                  <option key={d.value || "any"} value={d.value}>
                    {d.label}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Weekend only">
              <label
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  height: 36,
                  fontSize: 13,
                }}
              >
                <input
                  type="checkbox"
                  checked={weekendOnly}
                  onChange={(e) => {
                    setWeekendOnly(e.target.checked);
                    if (e.target.checked) setWeekday("");
                  }}
                />
                Sat–Sun
              </label>
            </Field>
          </div>
        )}
      </div>

      {isError && (
        <div className="empty card card-pad" style={{ marginBottom: 16 }}>
          Could not load report.{" "}
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => void refetch()}
          >
            Retry
          </button>
        </div>
      )}
      {isLoading && <div className="empty card card-pad">Loading…</div>}
      {!isLoading && !isError && rows.length === 0 && (
        <div className="empty card card-pad">
          No attendance in this filter scope.
        </div>
      )}

      {!isLoading && rows.length > 0 && (
        <div className="card" style={{ overflow: "auto" }}>
          <table className="tbl">
            <thead>
              <tr>
                <th>Sevadar</th>
                <th>Age</th>
                <th>Gender</th>
                <th>Days attended</th>
                <th>Last seen</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr
                  key={r.sevadar_id}
                  onClick={() =>
                    router.push(
                      `/sevadars/${r.sevadar_id}?tab=${encodeURIComponent("Attendance")}`,
                    )
                  }
                >
                  <td>
                    <div className="row" style={{ gap: 10 }}>
                      <Avatar name={r.sevadar_name} size={26} />
                      <b style={{ color: "var(--indigo)" }}>{r.sevadar_name}</b>
                    </div>
                  </td>
                  <td className="tnum">{r.age ?? "—"}</td>
                  <td>
                    {r.gender ? (
                      <GenderTag g={r.gender} />
                    ) : (
                      <span className="faint">—</span>
                    )}
                  </td>
                  <td className="tnum">{r.attendance_count}</td>
                  <td className="faint">
                    {r.last_attended
                      ? (formatDisplayDate(r.last_attended) ?? "—")
                      : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
