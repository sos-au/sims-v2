"use client";

/**
 * Attendance — aggregated seva attendance for the current centre over a
 * selectable period, with per-sevadar check-in. Row set = sevadars who have
 * at least one session in the selected period (from the dashboard rollup);
 * "Last seen" falls back to month-level precision (derived from the same
 * rollup's per-month breakdown) rather than firing a per-row query for exact
 * dates — there's no bulk "last attended day" endpoint to call cheaply.
 */
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { feedback } from "@/lib/feedback";
import { normalizeApiError } from "@/lib/api-error";
import { useQueryClient } from "@tanstack/react-query";
import { Icon } from "@/components/icon";
import { Can } from "@/components/can";
import { Avatar, Badge } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { Pagination } from "@/components/pagination";
import { ManualAttendance } from "@/components/attendance/manual-attendance";
import {
  downloadAttendanceCsv,
  downloadAttendanceRegisterCsv,
  useAttendanceDashboard,
  useRecordAttendance,
} from "@/lib/attendance-api";
import { useAllSevadars } from "@/lib/people-api";
import { queryKeys } from "@/lib/query-keys";
import type { SevadarCount } from "@/lib/api-types";
import { getTodayIsoDate } from "@/lib/utils";
import { withTotpStepUp } from "@/lib/with-totp-step-up";

type Preset = "week" | "month" | "year" | "all" | "custom";

const PRESETS: { key: Preset; label: string }[] = [
  { key: "week", label: "This week" },
  { key: "month", label: "This month" },
  { key: "year", label: "This year" },
  { key: "all", label: "All time" },
  { key: "custom", label: "Date range" },
];

const PAGE_SIZE = 20;

const dateInputStyle: React.CSSProperties = {
  height: 34,
  padding: "0 10px",
  borderRadius: 9,
  border: "1px solid var(--line)",
  background: "var(--surface)",
  fontSize: 13,
  color: "var(--ink)",
};

const ymdUtc = (d: Date) =>
  `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`;

function presetRange(
  p: Preset,
  from: string,
  to: string,
  timeZone?: string,
): { from: string | null; to: string | null } {
  const today = getTodayIsoDate(timeZone);
  const now = new Date(`${today}T00:00:00Z`);
  if (p === "custom") return { from: from || null, to: to || null };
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
function monthYearLabel(m: string): string {
  const [y, mo] = m.split("-");
  return `${MONTHS[Number(mo) - 1] ?? mo} ${y}`;
}
function lastSeenMonth(months: Record<string, number>): string | null {
  const keys = Object.keys(months).filter((k) => months[k] > 0);
  if (keys.length === 0) return null;
  keys.sort();
  return monthYearLabel(keys[keys.length - 1]);
}

function urlParam(key: string, fallback: string): string {
  if (typeof window === "undefined") return fallback;
  return new URLSearchParams(window.location.search).get(key) ?? fallback;
}

export default function AttendancePage() {
  const router = useRouter();
  const qc = useQueryClient();
  const { centreId, centre } = useCentre();
  const [preset, setPreset] = React.useState<Preset>(
    () => urlParam("preset", "year") as Preset,
  );
  const [customFrom, setCustomFrom] = React.useState(() =>
    urlParam("from", ""),
  );
  const [customTo, setCustomTo] = React.useState(() => urlParam("to", ""));
  const [sevaAreaId, setSevaAreaId] = React.useState("");
  const [search, setSearch] = React.useState("");
  const [page, setPage] = React.useState(0);

  function clearAllFilters() {
    setSearch("");
    setSevaAreaId("");
    setPreset("year");
    setCustomFrom("");
    setCustomTo("");
    setPage(0);
  }

  // Persist filters in the URL so leaving for a sevadar and coming back
  // (browser Back) restores them instead of resetting to defaults.
  React.useEffect(() => {
    const p = new URLSearchParams();
    if (preset !== "year") p.set("preset", preset);
    if (preset === "custom") {
      if (customFrom) p.set("from", customFrom);
      if (customTo) p.set("to", customTo);
    }
    const qs = p.toString();
    router.replace(qs ? `/attendance?${qs}` : "/attendance", { scroll: false });
  }, [preset, customFrom, customTo, router]);

  const { from, to } = presetRange(
    preset,
    customFrom,
    customTo,
    centre?.timezone,
  );
  const invalidRange =
    preset === "custom" && !!from && !!to && from.localeCompare(to) > 0;

  const { data, isLoading } = useAttendanceDashboard({
    centreId,
    enabled: !invalidRange,
    from: invalidRange ? customFrom : from,
    to: invalidRange ? customTo : to,
    sevaAreaId: sevaAreaId || null,
  });

  const todayIso = getTodayIsoDate(centre?.timezone);
  const { data: todayData } = useAttendanceDashboard({
    centreId,
    from: todayIso,
    to: todayIso,
  });
  const checkedInTodayIds = React.useMemo(
    () => new Set((todayData?.by_sevadar ?? []).map((s) => s.sevadar_id)),
    [todayData],
  );

  // Current seva-area assignment per sevadar (for both the "Seva area" column
  // and the area picker) — one bulk fetch rather than a per-row query. Sourced
  // from the sevadar directory, not the attendance rollup's by_area: not every
  // attendance row carries a linked seva_area_id, so that list is unreliably
  // sparse — the directory's current assignment always has one. Fully
  // paginated (not a single capped fetch) so a centre with more than one
  // page of sevadars doesn't silently lose rows off the end.
  const { data: sevadarDirectory } = useAllSevadars(centreId);
  const areaOptions = React.useMemo(() => {
    const byId = new Map<string, string>();
    for (const s of sevadarDirectory ?? []) {
      const id = s.current_seva?.seva_area_id;
      const area = s.current_seva?.area;
      if (id && area) byId.set(id, area);
    }
    return Array.from(byId, ([value, label]) => ({ value, label })).sort(
      (a, b) => a.label.localeCompare(b.label),
    );
  }, [sevadarDirectory]);
  const areaById = React.useMemo(() => {
    const m = new Map<string, string>();
    for (const s of sevadarDirectory ?? []) {
      m.set(s.id, s.current_seva?.area ?? "—");
    }
    return m;
  }, [sevadarDirectory]);

  const allRows = data?.by_sevadar ?? [];
  const filteredRows = search.trim()
    ? allRows.filter((s) =>
        s.name.toLowerCase().includes(search.trim().toLowerCase()),
      )
    : allRows;
  const total = filteredRows.length;
  const rows = filteredRows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

  // Reset to page 0 whenever a filter narrows the result set (React-sanctioned
  // state-adjustment-during-render, not an effect).
  const filterKey = [
    preset,
    customFrom,
    customTo,
    sevaAreaId,
    search,
    centreId,
  ].join("|");
  const [prevFilterKey, setPrevFilterKey] = React.useState(filterKey);
  if (filterKey !== prevFilterKey) {
    setPrevFilterKey(filterKey);
    setPage(0);
  }

  const [downloading, setDownloading] = React.useState(false);
  const [downloadingRegister, setDownloadingRegister] = React.useState(false);

  async function handleDownloadCsv() {
    if (invalidRange) {
      feedback.error("Start date must be on or before end date");
      return;
    }
    setDownloading(true);
    try {
      await withTotpStepUp(() =>
        downloadAttendanceCsv({
          centreId,
          from,
          to,
          sevaAreaId: sevaAreaId || null,
        }),
      );
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: "Could not download attendance",
        description: "Try again.",
      });
    } finally {
      setDownloading(false);
    }
  }

  async function handleDownloadRegisterCsv() {
    if (invalidRange) {
      feedback.error("Start date must be on or before end date");
      return;
    }
    setDownloadingRegister(true);
    try {
      await withTotpStepUp(() =>
        downloadAttendanceRegisterCsv({
          centreId,
          from,
          to,
          sevaAreaId: sevaAreaId || null,
        }),
      );
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: "Could not download attendance register",
        description: "Try again.",
      });
    } finally {
      setDownloadingRegister(false);
    }
  }

  const periodLabel = PRESETS.find((p) => p.key === preset)?.label ?? "Period";

  return (
    <div className="page page-wide fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} · Attendance</div>
          <h1 className="title">Sevadar Attendance</h1>
          <p className="subtitle">
            Aggregated seva attendance for this centre.
          </p>
        </div>
        <Can permission="attendance.export" centreId={centreId}>
          <div className="row" style={{ gap: 8 }}>
            <button
              className="btn btn-ghost"
              onClick={handleDownloadCsv}
              disabled={downloading || downloadingRegister}
            >
              <Icon name="download" />{" "}
              {downloading ? "Downloading…" : "Download CSV"}
            </button>
            <button
              className="btn btn-ghost"
              onClick={handleDownloadRegisterCsv}
              disabled={downloading || downloadingRegister}
            >
              <Icon name="download" />{" "}
              {downloadingRegister ? "Downloading…" : "Download register CSV"}
            </button>
          </div>
        </Can>
      </div>

      {/* headline stats */}
      <div
        className="row"
        style={{ gap: 14, flexWrap: "wrap", marginBottom: 18 }}
      >
        <Stat
          label="Total sessions logged"
          value={(data?.total_sessions ?? 0).toLocaleString()}
        />
        <Stat
          label="Sevadars attended"
          value={(data?.distinct_sevadars ?? 0).toLocaleString()}
        />
        <Stat
          label="Checked in today"
          value={checkedInTodayIds.size.toLocaleString()}
        />
      </div>

      <hr
        style={{
          border: 0,
          borderTop: "1px solid var(--line-strong)",
          margin: "0 0 18px",
        }}
      />

      <Can permission="attendance.write" centreId={centreId}>
        <ManualAttendance centreId={centreId} timeZone={centre?.timezone} />
      </Can>

      <hr
        style={{
          border: 0,
          borderTop: "1px solid var(--line-strong)",
          margin: "0 0 18px",
        }}
      />

      {/* filters */}
      <div className="card card-pad" style={{ marginBottom: 18 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 12 }}>
          Search Attendance
        </h2>
        <div className="list-toolbar">
          <div className="searchbar list-toolbar-search">
            <Icon name="search" />
            <input
              placeholder="Search sevadar…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <select
            className="toolbar-select"
            value={sevaAreaId}
            onChange={(e) => setSevaAreaId(e.target.value)}
          >
            <option value="">All areas</option>
            {areaOptions.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <div className="seg">
            {PRESETS.map((p) => (
              <button
                key={p.key}
                className={preset === p.key ? "on" : ""}
                onClick={() => setPreset(p.key)}
                style={{ flex: "1 1 0" }}
              >
                {p.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={clearAllFilters}
          >
            Clear All
          </button>
          <span className="muted list-toolbar-results">
            {total.toLocaleString()} results
          </span>
        </div>

        {preset === "custom" && (
          <div
            className="row"
            style={{
              gap: 10,
              flexWrap: "wrap",
              alignItems: "center",
              marginTop: 14,
            }}
          >
            <span className="faint" style={{ fontSize: 13 }}>
              From
            </span>
            <input
              type="date"
              value={customFrom}
              onChange={(e) => setCustomFrom(e.target.value)}
              style={dateInputStyle}
            />
            <span className="faint" style={{ fontSize: 13 }}>
              To
            </span>
            <input
              type="date"
              value={customTo}
              onChange={(e) => setCustomTo(e.target.value)}
              style={dateInputStyle}
            />
          </div>
        )}
      </div>

      {/* sevadar list */}
      <div className="card" style={{ overflow: "hidden" }}>
        <table className="tbl">
          <thead>
            <tr>
              <th>Sevadar</th>
              <th>Age</th>
              <th>Seva area</th>
              <th>{periodLabel}</th>
              <th>Last seen</th>
              <th style={{ width: 120 }} />
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr style={{ cursor: "default" }}>
                <td colSpan={6} className="faint" style={{ padding: 16 }}>
                  Loading…
                </td>
              </tr>
            )}
            {!isLoading && rows.length === 0 && (
              <tr style={{ cursor: "default" }}>
                <td colSpan={6} className="faint" style={{ padding: 16 }}>
                  No attendance in this period.
                </td>
              </tr>
            )}
            {rows.map((s) => (
              <SevadarRow
                key={s.sevadar_id}
                row={s}
                area={areaById.get(s.sevadar_id) ?? "—"}
                checkedInToday={checkedInTodayIds.has(s.sevadar_id)}
                onChecked={() => {
                  qc.invalidateQueries({
                    queryKey: queryKeys.attendance.dashboardAll,
                  });
                }}
              />
            ))}
          </tbody>
        </table>
      </div>
      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={total}
        onPage={setPage}
        style={{ marginTop: 16 }}
      />
    </div>
  );
}

function Stat({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div
      className="card card-pad"
      style={{ padding: "14px 18px", minWidth: 170, flex: "1 1 170px" }}
    >
      <div className="faint" style={{ fontSize: 13, fontWeight: 600 }}>
        {label}
      </div>
      <div
        style={{
          fontSize: 24,
          fontWeight: 800,
          color: "var(--ink)",
          marginTop: 6,
        }}
      >
        {value}
      </div>
    </div>
  );
}

function SevadarRow({
  row,
  area,
  checkedInToday,
  onChecked,
}: {
  row: SevadarCount;
  area: string;
  checkedInToday: boolean;
  onChecked: () => void;
}) {
  const checkIn = useRecordAttendance(row.sevadar_id);
  const lastSeen = lastSeenMonth(row.months);

  const act = () => {
    checkIn.mutate(
      {},
      {
        onSuccess: () => {
          feedback.success(`${row.name} checked in`);
          onChecked();
        },
        onError: (e: unknown) => {
          const normalized = normalizeApiError(e, {
            title: "Could not check in",
            description: "Try again.",
          });
          feedback.error({
            title:
              normalized.status === 409
                ? "Already checked in today"
                : normalized.title,
            description: normalized.description,
          });
        },
      },
    );
  };

  return (
    <tr style={{ cursor: "default" }}>
      <td>
        <div className="row" style={{ gap: 10 }}>
          <Avatar name={row.name} size={30} />
          <Link
            href={`/sevadars/${row.sevadar_id}?tab=Attendance`}
            style={{ fontWeight: 600, color: "var(--ink)" }}
          >
            {row.name}
          </Link>
        </div>
      </td>
      <td className="tnum" style={{ color: "var(--ink-soft)" }}>
        {row.age ?? "—"}
      </td>
      <td style={{ color: "var(--ink-soft)" }}>{area}</td>
      <td className="tnum" style={{ color: "var(--ink-soft)" }}>
        {row.sessions}
      </td>
      <td>
        {checkedInToday ? (
          <Badge kind="ok">Today</Badge>
        ) : (
          <span style={{ color: "var(--ink-soft)", fontSize: 13 }}>
            {lastSeen ?? "—"}
          </span>
        )}
      </td>
      <td style={{ textAlign: "right" }}>
        {checkedInToday ? (
          <span className="faint" style={{ fontSize: 12.5 }}>
            <Icon
              name="check"
              style={{ width: 13, height: 13, verticalAlign: "-2px" }}
            />{" "}
            Marked
          </span>
        ) : (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={act}
            disabled={checkIn.isPending}
          >
            {checkIn.isPending ? "Checking in…" : "Check in"}
          </button>
        )}
      </td>
    </tr>
  );
}
