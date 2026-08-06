"use client";

/**
 * Sevadar Attendance Report — Spec 10 RPT-01 (v1 Attendance Report parity).
 */
import * as React from "react";
import Link from "next/link";
import { toast } from "sonner";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { Field, inputStyle } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import {
  downloadSevadarAttendanceCsv,
  useSevadarAttendanceReport,
} from "@/lib/attendance-report-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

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
  const { centreId } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("reports.attendance.read");

  const [dateFrom, setDateFrom] = React.useState(firstOfMonth);
  const [dateTo, setDateTo] = React.useState(todayIso);
  const [year, setYear] = React.useState("");
  const [quarter, setQuarter] = React.useState("");
  const [weekday, setWeekday] = React.useState("");
  const [weekendOnly, setWeekendOnly] = React.useState(false);
  const [exporting, setExporting] = React.useState(false);

  const filters = {
    centreId,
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
      toast.success("Attendance report CSV downloaded");
    } catch {
      toast.error("Export failed — check export permission / MFA");
    } finally {
      setExporting(false);
    }
  }

  if (meLoading) {
    return <div style={{ padding: 24, color: "var(--muted)" }}>Loading…</div>;
  }
  if (!canRead) {
    return (
      <div style={{ padding: 24 }}>
        <p style={{ color: "var(--muted)" }}>
          You do not have permission to view the sevadar attendance report.
        </p>
        <Link href="/reports">← Reports</Link>
      </div>
    );
  }

  const rows = data?.rows ?? [];
  const summary = data?.summary;

  return (
    <div style={{ padding: "20px 24px 48px" }}>
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "space-between",
          gap: 16,
          marginBottom: 16,
        }}
      >
        <div>
          <Link
            href="/reports"
            style={{
              fontSize: 13,
              color: "var(--muted)",
              textDecoration: "none",
            }}
          >
            ← Reports
          </Link>
          <h1 style={{ fontSize: 22, margin: "6px 0 0" }}>
            Sevadar attendance report
          </h1>
          <p style={{ margin: "6px 0 0", color: "var(--muted)", fontSize: 13 }}>
            Distinct attendance days per sevadar with contact, status, card and
            seva area columns (v1 Attendance Report parity).
          </p>
        </div>
        <Can permission="reports.attendance.export" centreId={centreId}>
          <button
            type="button"
            className="btn btn-soft"
            disabled={exporting || isLoading}
            onClick={() => void onExport()}
          >
            <Icon name="download" style={{ width: 14, height: 14 }} />
            {exporting ? "Exporting…" : "Export CSV"}
          </button>
        </Can>
      </div>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fill, minmax(160px, 1fr))",
          gap: 12,
          marginBottom: 16,
        }}
      >
        <Field label="From">
          <input
            type="date"
            style={inputStyle}
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
          />
        </Field>
        <Field label="To">
          <input
            type="date"
            style={inputStyle}
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
          />
        </Field>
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

      {summary && (
        <p style={{ fontSize: 13, color: "var(--muted)", marginBottom: 12 }}>
          {summary.sevadar_count} sevadar
          {summary.sevadar_count === 1 ? "" : "s"} ·{" "}
          {summary.total_attendance_days} attendance day
          {summary.total_attendance_days === 1 ? "" : "s"}
          {summary.date_from || summary.date_to
            ? ` · ${summary.date_from ?? "…"} → ${summary.date_to ?? "…"}`
            : null}
        </p>
      )}

      {isLoading ? (
        <p style={{ color: "var(--muted)" }}>Loading…</p>
      ) : isError ? (
        <p style={{ color: "var(--discont)" }}>
          Could not load report.{" "}
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => void refetch()}
          >
            Retry
          </button>
        </p>
      ) : rows.length === 0 ? (
        <p style={{ color: "var(--muted)" }}>
          No attendance in this filter scope.
        </p>
      ) : (
        <div style={{ overflowX: "auto" }}>
          <table
            style={{
              width: "100%",
              borderCollapse: "collapse",
              fontSize: 13,
            }}
          >
            <thead>
              <tr
                style={{
                  textAlign: "left",
                  borderBottom: "1px solid var(--line)",
                }}
              >
                {[
                  "Sevadar",
                  "Phone",
                  "Email",
                  "Emergency",
                  "Suburb",
                  "Postcode",
                  "Age",
                  "Days",
                  "Status",
                  "Card ID",
                  "Seva areas",
                  "Sub-areas",
                ].map((h) => (
                  <th
                    key={h}
                    style={{ padding: "8px 10px", whiteSpace: "nowrap" }}
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr
                  key={r.sevadar_id}
                  style={{ borderBottom: "1px solid var(--line)" }}
                >
                  <td style={{ padding: "8px 10px" }}>
                    <Link href={`/sevadars/${r.sevadar_id}`}>
                      {r.sevadar_name}
                    </Link>
                  </td>
                  <td style={{ padding: "8px 10px" }}>{r.phone ?? "—"}</td>
                  <td style={{ padding: "8px 10px" }}>{r.email ?? "—"}</td>
                  <td style={{ padding: "8px 10px" }}>
                    {r.emergency_contact ?? "—"}
                  </td>
                  <td style={{ padding: "8px 10px" }}>{r.suburb ?? "—"}</td>
                  <td style={{ padding: "8px 10px" }}>{r.postcode ?? "—"}</td>
                  <td style={{ padding: "8px 10px" }}>{r.age ?? "—"}</td>
                  <td style={{ padding: "8px 10px", fontWeight: 600 }}>
                    {r.attendance_count}
                  </td>
                  <td style={{ padding: "8px 10px" }}>{r.status}</td>
                  <td style={{ padding: "8px 10px" }}>{r.card_id ?? "—"}</td>
                  <td style={{ padding: "8px 10px" }}>{r.seva_areas || "—"}</td>
                  <td style={{ padding: "8px 10px" }}>
                    {r.seva_sub_areas || "—"}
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
