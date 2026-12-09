"use client";

/**
 * Sevadar Attendance Report — Spec 10 RPT-01 (v1 Attendance Report parity).
 * Default filter row mirrors the design (search + date range); the richer
 * year/quarter/weekday filters the design doesn't have live behind
 * "More filters" instead of being dropped.
 */
import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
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
import { useReportEvents } from "@/lib/allocation-api";
import { leafOptions, useSevaAreaFullTree } from "@/lib/areas-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { formatDisplayDate, getTodayIsoDate } from "@/lib/utils";

const QUARTERS = [1, 2, 3, 4] as const;

// ISO weekday numbers, Monday = 1.
const WEEKDAYS = [
  { value: 1, label: "Mon" },
  { value: 2, label: "Tue" },
  { value: 3, label: "Wed" },
  { value: 4, label: "Thu" },
  { value: 5, label: "Fri" },
  { value: 6, label: "Sat" },
  { value: 7, label: "Sun" },
] as const;

function toggle(values: number[], value: number): number[] {
  return values.includes(value)
    ? values.filter((v) => v !== value)
    : [...values, value].sort((a, b) => a - b);
}

const checkboxRowStyle: React.CSSProperties = {
  display: "flex",
  flexWrap: "wrap",
  alignItems: "center",
  gap: 10,
  minHeight: 36,
  fontSize: 13,
};

const checkboxLabelStyle: React.CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: 4,
};

// Field renders a <label>, which cannot hold the checkboxes' own labels, so
// checkbox groups use a fieldset styled to match the filter panel's labels.
function CheckboxGroup({
  legend,
  children,
}: {
  legend: string;
  children: React.ReactNode;
}) {
  return (
    <fieldset
      className="col"
      style={{ gap: 6, border: 0, padding: 0, margin: 0, minWidth: 0 }}
    >
      <legend
        style={{
          fontSize: 12.5,
          fontWeight: 600,
          letterSpacing: "0.04em",
          textTransform: "uppercase",
          color: "var(--ink-soft)",
          padding: 0,
          marginBottom: 6,
        }}
      >
        {legend}
      </legend>
      <div style={checkboxRowStyle}>{children}</div>
    </fieldset>
  );
}

function firstOfMonth(): string {
  return `${getTodayIsoDate().slice(0, 8)}01`;
}

export default function SevadarAttendanceReportPage() {
  const router = useRouter();
  const { centre, centreId, isAllCentres } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("reports.attendance.read");

  const [search, setSearch] = React.useState("");
  const [dateFrom, setDateFrom] = React.useState(firstOfMonth);
  const [dateTo, setDateTo] = React.useState(() => getTodayIsoDate());
  const [year, setYear] = React.useState("");
  const [quarters, setQuarters] = React.useState<number[]>([]);
  const [weekdays, setWeekdays] = React.useState<number[]>([]);
  const [eventId, setEventId] = React.useState("");
  const [categoryId, setCategoryId] = React.useState("");
  const [sevaAreaId, setSevaAreaId] = React.useState("");
  const [moreOpen, setMoreOpen] = React.useState(false);
  const [exporting, setExporting] = React.useState(false);

  // Event -> category -> seva area mirrors the Attendance dashboard, so each
  // list narrows the next and same-named areas of other events drop out.
  const { data: events = [] } = useReportEvents(centreId, isAllCentres);
  const { data: tree = [] } = useSevaAreaFullTree(
    undefined,
    isAllCentres ? undefined : centreId,
  );
  const eventTypeId =
    events.find((event) => event.id === eventId)?.event_type_id ?? null;
  const eventTree = React.useMemo(
    () =>
      eventTypeId
        ? tree.filter((category) => category.event_type_id === eventTypeId)
        : tree,
    [eventTypeId, tree],
  );
  const categoryOptions = React.useMemo(() => {
    const nameCounts = new Map<string, number>();
    for (const c of eventTree) {
      nameCounts.set(c.name, (nameCounts.get(c.name) ?? 0) + 1);
    }
    return eventTree.map((c) => {
      const ambiguous = (nameCounts.get(c.name) ?? 0) > 1;
      const eventHint = events.find(
        (ev) => ev.event_type_id === c.event_type_id,
      )?.name;
      return {
        value: c.id,
        label: ambiguous && eventHint ? `${c.name} · ${eventHint}` : c.name,
      };
    });
  }, [eventTree, events]);
  // Valid selections are derived from the current option lists rather than
  // cleared in effects, so a stale id simply stops applying.
  const selectedCategory = eventTree.find((c) => c.id === categoryId) ?? null;
  const sevaAreaOptions = React.useMemo(() => {
    const nodes = selectedCategory
      ? (selectedCategory.children ?? [])
      : eventTree.flatMap((c) => c.children ?? []);
    return leafOptions(nodes).sort((a, b) => a.name.localeCompare(b.name));
  }, [eventTree, selectedCategory]);
  const validSevaAreaId = sevaAreaOptions.some((o) => o.id === sevaAreaId)
    ? sevaAreaId
    : "";

  const filters = {
    centreId,
    allCentres: isAllCentres,
    search: search.trim() || null,
    dateFrom: dateFrom || null,
    dateTo: dateTo || null,
    year: year ? Number(year) : null,
    quarter: quarters,
    weekday: weekdays,
    eventTypeId,
    category: selectedCategory?.name ?? null,
    sevaAreaId: validSevaAreaId || null,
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
    setDateTo(getTodayIsoDate());
    setYear("");
    setQuarters([]);
    setWeekdays([]);
    setEventId("");
    setCategoryId("");
    setSevaAreaId("");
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
            style={{ gap: 6, fontSize: 12.5 }}
          >
            <Icon name="chevLeft" style={{ width: 14, height: 14 }} /> Reports
          </Link>
          <h1 className="title" style={{ marginTop: 8 }}>
            Sevadar Attendance Report
          </h1>
          <p className="subtitle">
            {centre?.name ?? "Centre"} — distinct attendance days per sevadar.
          </p>
        </div>
        <Can permission="reports.attendance.export" centreId={centreId}>
          <SimsActionButton
            type="button"
            className="btn btn-ghost"
            disabled={exporting || isLoading}
            onClick={() => void onExport()}
          >
            <Icon name="download" style={{ width: 14, height: 14 }} />
            {exporting ? "Exporting…" : "Download CSV"}
          </SimsActionButton>
        </Can>
      </div>

      <SimsSurface className="card card-pad" style={{ marginBottom: 16 }}>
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
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => setMoreOpen((v) => !v)}
          >
            More filters
          </SimsActionButton>
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={clearAllFilters}
          >
            Clear All
          </SimsActionButton>
          <span className="muted list-toolbar-results">
            {summary
              ? `${rows.length.toLocaleString()} of ${summary.sevadar_count.toLocaleString()} results`
              : ""}
          </span>
        </div>

        {moreOpen && (
          <div
            className="col"
            style={{
              gap: 12,
              marginTop: 14,
              paddingTop: 14,
              borderTop: "1px solid var(--line-soft)",
            }}
          >
            <div className="filter-panel-grid">
              <Field label="Event">
                <select
                  style={inputStyle}
                  value={eventId}
                  onChange={(e) => {
                    setEventId(e.target.value);
                    setCategoryId("");
                    setSevaAreaId("");
                  }}
                  aria-label="Event"
                >
                  <option value="">All events</option>
                  {events.map((ev) => (
                    <option key={ev.id} value={ev.id}>
                      {ev.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Category">
                <select
                  style={inputStyle}
                  value={selectedCategory?.id ?? ""}
                  onChange={(e) => {
                    setCategoryId(e.target.value);
                    setSevaAreaId("");
                  }}
                  aria-label="Category"
                >
                  <option value="">All categories</option>
                  {categoryOptions.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Seva area">
                <select
                  style={inputStyle}
                  value={validSevaAreaId}
                  onChange={(e) => setSevaAreaId(e.target.value)}
                  aria-label="Seva area"
                >
                  <option value="">All seva areas</option>
                  {sevaAreaOptions.map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.name}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <div className="filter-panel-grid">
              <Field label="By Year">
                <input
                  type="number"
                  style={inputStyle}
                  placeholder="Optional"
                  value={year}
                  onChange={(e) => setYear(e.target.value)}
                />
              </Field>
              <CheckboxGroup legend="By Quarter">
                {QUARTERS.map((q) => (
                  <label key={q} style={checkboxLabelStyle}>
                    <input
                      type="checkbox"
                      checked={quarters.includes(q)}
                      onChange={() => setQuarters((v) => toggle(v, q))}
                    />
                    Q{q}
                  </label>
                ))}
              </CheckboxGroup>
              <CheckboxGroup legend="By Days">
                {WEEKDAYS.map((d) => (
                  <label key={d.value} style={checkboxLabelStyle}>
                    <input
                      type="checkbox"
                      checked={weekdays.includes(d.value)}
                      onChange={() => setWeekdays((v) => toggle(v, d.value))}
                    />
                    {d.label}
                  </label>
                ))}
              </CheckboxGroup>
            </div>
          </div>
        )}
      </SimsSurface>

      {isError && (
        <SimsSurface
          className="empty card card-pad"
          style={{ marginBottom: 16 }}
        >
          Could not load report.{" "}
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => void refetch()}
          >
            Retry
          </SimsActionButton>
        </SimsSurface>
      )}
      {isLoading && (
        <SimsSurface className="empty card card-pad">Loading…</SimsSurface>
      )}
      {!isLoading && !isError && rows.length === 0 && (
        <SimsSurface className="empty card card-pad">
          No attendance in this filter scope.
        </SimsSurface>
      )}

      {!isLoading && rows.length > 0 && (
        <SimsSurface className="card" style={{ overflow: "auto" }}>
          <SimsRecordsTable className="tbl">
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
          </SimsRecordsTable>
        </SimsSurface>
      )}
    </div>
  );
}
