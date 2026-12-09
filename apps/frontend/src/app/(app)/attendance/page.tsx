"use client";

/**
 * Attendance — aggregated seva attendance for the current centre over a
 * selectable period, with per-sevadar check-in. Row set = sevadars who have
 * at least one session in the selected period (from the dashboard rollup);
 * "Last seen" falls back to month-level precision (derived from the same
 * rollup's per-month breakdown) rather than firing a per-row query for exact
 * dates — there's no bulk "last attended day" endpoint to call cheaply.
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
import { normalizeApiError } from "@/lib/api-error";
import { fileUrl } from "@/lib/api";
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
  useAttendanceToday,
  useCheckoutAttendance,
  useRecordAttendance,
} from "@/lib/attendance-api";
import { leafOptions, useSevaAreaFullTree } from "@/lib/areas-api";
import { useReportEvents } from "@/lib/allocation-api";
import { useAllSevadars } from "@/lib/people-api";
import { queryKeys } from "@/lib/query-keys";
import type { SevadarCount } from "@/lib/api-types";
import { getTodayIsoDate } from "@/lib/utils";
import {
  dateInputStyle,
  PRESETS,
  presetRange,
  type Preset,
} from "@/lib/attendance-range";
import { withTotpStepUp } from "@/lib/with-totp-step-up";

const PAGE_SIZE = 20;

function fmtPhone(p?: string | null) {
  if (!p) return "";
  const d = p.replace(/\s/g, "");
  if (/^04\d{8}$/.test(d))
    return d.slice(0, 4) + " " + d.slice(4, 7) + " " + d.slice(7);
  return p;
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
  const { centreId, centre, isAllCentres } = useCentre();
  const [preset, setPreset] = React.useState<Preset>(
    () => urlParam("preset", "year") as Preset,
  );
  const [customFrom, setCustomFrom] = React.useState(() =>
    urlParam("from", ""),
  );
  const [customTo, setCustomTo] = React.useState(() => urlParam("to", ""));
  const [eventId, setEventId] = React.useState("");
  const [categoryId, setCategoryId] = React.useState("");
  const [sevaAreaId, setSevaAreaId] = React.useState("");
  const [search, setSearch] = React.useState("");
  const [page, setPage] = React.useState(0);

  function clearAllFilters() {
    setSearch("");
    setEventId("");
    setCategoryId("");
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

  const { from, to } = presetRange(preset, customFrom, customTo);
  const invalidRange =
    preset === "custom" && !!from && !!to && from.localeCompare(to) > 0;

  const { data: events = [] } = useReportEvents(centreId, isAllCentres);
  const { data: tree = [] } = useSevaAreaFullTree(
    undefined,
    isAllCentres ? undefined : centreId,
  );
  const eventTypeId = React.useMemo(
    () => events.find((event) => event.id === eventId)?.event_type_id ?? null,
    [events, eventId],
  );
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
      const ambiguous = !eventTypeId && (nameCounts.get(c.name) ?? 0) > 1;
      const eventHint = events.find(
        (ev) => ev.event_type_id === c.event_type_id,
      )?.name;
      return {
        value: c.id,
        label: ambiguous && eventHint ? `${c.name} · ${eventHint}` : c.name,
      };
    });
  }, [eventTree, eventTypeId, events]);
  // Derive valid selections from the current option lists instead of clearing
  // stale ids in effects (avoids set-state-in-effect cascading renders).
  const selectedCategory = React.useMemo(
    () => eventTree.find((c) => c.id === categoryId) ?? null,
    [eventTree, categoryId],
  );
  const validCategoryId = selectedCategory?.id ?? "";
  const sevaAreaOptions = React.useMemo(() => {
    const nodes = selectedCategory
      ? (selectedCategory.children ?? [])
      : eventTree.flatMap((c) => c.children ?? []);
    return leafOptions(nodes).sort((a, b) => a.name.localeCompare(b.name));
  }, [eventTree, selectedCategory]);
  const validSevaAreaId = sevaAreaOptions.some(
    (option) => option.id === sevaAreaId,
  )
    ? sevaAreaId
    : "";
  const categoryName = selectedCategory?.name ?? null;

  const dashboardFilters = {
    centreId,
    allCentres: isAllCentres,
    from: invalidRange ? customFrom : from,
    to: invalidRange ? customTo : to,
    eventTypeId: eventTypeId || null,
    category: categoryName,
    sevaAreaId: validSevaAreaId || null,
  };

  const { data, isLoading } = useAttendanceDashboard({
    ...dashboardFilters,
    enabled: !invalidRange,
  });

  const todayIso = getTodayIsoDate();
  const { data: todayData } = useAttendanceDashboard({
    centreId,
    allCentres: isAllCentres,
    from: todayIso,
    to: todayIso,
  });
  const checkedInTodayIds = React.useMemo(
    () => new Set((todayData?.by_sevadar ?? []).map((s) => s.sevadar_id)),
    [todayData],
  );

  // Current seva-area assignment per sevadar for the table column — one bulk
  // fetch rather than a per-row query. Fully paginated so large centres don't
  // silently drop rows. When a Seva area filter is active, show that area
  // instead of current_seva (sevadars often have multiple active sevas, and
  // current_seva picks one that may not be the filter match).
  const { data: sevadarDirectory } = useAllSevadars(centreId);
  const filteredAreaLabel = React.useMemo(() => {
    if (!validSevaAreaId) return null;
    return (
      sevaAreaOptions.find((option) => option.id === validSevaAreaId)?.name ??
      null
    );
  }, [validSevaAreaId, sevaAreaOptions]);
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
    eventId,
    validCategoryId,
    validSevaAreaId,
    search,
    centreId,
    isAllCentres,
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
          eventTypeId: eventTypeId || null,
          category: categoryName,
          sevaAreaId: validSevaAreaId || null,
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
          eventTypeId: eventTypeId || null,
          category: categoryName,
          sevaAreaId: validSevaAreaId || null,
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
            <SimsActionButton
              className="btn btn-ghost"
              onClick={handleDownloadCsv}
              disabled={downloading || downloadingRegister}
            >
              <Icon name="download" />{" "}
              {downloading ? "Downloading…" : "Download CSV"}
            </SimsActionButton>
            <SimsActionButton
              className="btn btn-ghost"
              onClick={handleDownloadRegisterCsv}
              disabled={downloading || downloadingRegister}
            >
              <Icon name="download" />{" "}
              {downloadingRegister ? "Downloading…" : "Download register CSV"}
            </SimsActionButton>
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

      <Can permission="attendance.manual" centreId={centreId}>
        <ManualAttendance centreId={centreId} />
      </Can>

      <hr
        style={{
          border: 0,
          borderTop: "1px solid var(--line-strong)",
          margin: "0 0 18px",
        }}
      />

      {/* filters */}
      <SimsSurface className="card card-pad" style={{ marginBottom: 18 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 12 }}>
          Search Attendance
        </h2>
        <div className="list-toolbar">
          <div
            className="searchbar list-toolbar-search"
            style={{ maxWidth: 180 }}
          >
            <Icon name="search" />
            <input
              placeholder="Search sevadar…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <select
            className="toolbar-select"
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
          <select
            className="toolbar-select"
            value={validCategoryId}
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
          <select
            className="toolbar-select"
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
          <div className="seg" style={{ fontSize: 12.5 }}>
            {PRESETS.map((p) => (
              <button
                key={p.key}
                className={preset === p.key ? "on" : ""}
                onClick={() => setPreset(p.key)}
                style={{ flex: "1 1 0", padding: "0 8px" }}
              >
                {p.label}
              </button>
            ))}
          </div>
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={clearAllFilters}
          >
            Clear All
          </SimsActionButton>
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
      </SimsSurface>

      {/* sevadar list */}
      <SimsSurface className="card" style={{ overflow: "hidden" }}>
        <SimsRecordsTable className="tbl">
          <thead>
            <tr>
              <th>Sevadar</th>
              <th>Phone</th>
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
                <td colSpan={7} className="faint" style={{ padding: 16 }}>
                  Loading…
                </td>
              </tr>
            )}
            {!isLoading && rows.length === 0 && (
              <tr style={{ cursor: "default" }}>
                <td colSpan={7} className="faint" style={{ padding: 16 }}>
                  No attendance in this period.
                </td>
              </tr>
            )}
            {rows.map((s) => (
              <SevadarRow
                key={s.sevadar_id}
                row={s}
                area={filteredAreaLabel ?? areaById.get(s.sevadar_id) ?? "—"}
                checkedInToday={checkedInTodayIds.has(s.sevadar_id)}
                onChecked={() => {
                  qc.invalidateQueries({
                    queryKey: queryKeys.attendance.dashboardAll,
                  });
                }}
              />
            ))}
          </tbody>
        </SimsRecordsTable>
      </SimsSurface>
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
    <SimsSurface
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
    </SimsSurface>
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
  const { data: today } = useAttendanceToday(row.sevadar_id);
  const checkIn = useRecordAttendance(row.sevadar_id);
  const checkout = useCheckoutAttendance(row.sevadar_id);
  const openSession = today?.status === "CHECKED_IN";
  const busy = checkIn.isPending || checkout.isPending;
  const lastSeen = lastSeenMonth(row.months);

  const act = () => {
    if (openSession) {
      checkout.mutate(undefined, {
        onSuccess: () => {
          feedback.success(`${row.name} checked out`);
          onChecked();
        },
        onError: (e: unknown) =>
          feedback.errorFrom(e, {
            title: "Could not check out",
            description: "Try again.",
          }),
      });
      return;
    }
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
                ? "Already checked in"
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
        <div className="row" style={{ gap: 11 }}>
          <Avatar name={row.name} size={36} src={fileUrl(row.photo_url)} />
          <Link
            href={`/sevadars/${row.sevadar_id}?tab=Attendance`}
            style={{ fontWeight: 600 }}
          >
            {row.name}
          </Link>
        </div>
      </td>
      <td>
        <span
          className="row"
          style={{
            gap: 7,
            fontSize: 13,
            fontWeight: 600,
            color: "var(--ink-soft)",
          }}
        >
          <Icon
            name="phone"
            style={{
              width: 14,
              height: 14,
              color: "var(--ink-faint)",
            }}
          />
          {fmtPhone(row.mobile) || "—"}
        </span>
      </td>
      <td className="tnum" style={{ color: "var(--ink-soft)" }}>
        {row.age ?? "—"}
      </td>
      <td style={{ color: "var(--ink-soft)" }}>{area}</td>
      <td className="tnum" style={{ color: "var(--ink-soft)" }}>
        {row.sessions}
      </td>
      <td>
        {checkedInToday || openSession ? (
          <Badge kind="ok">Today</Badge>
        ) : (
          <span style={{ color: "var(--ink-soft)", fontSize: 13 }}>
            {lastSeen ?? "—"}
          </span>
        )}
      </td>
      <td style={{ textAlign: "right" }}>
        <SimsActionButton
          type="button"
          className={`btn btn-sm ${openSession ? "btn-ghost" : "btn-primary"}`}
          onClick={act}
          disabled={busy}
        >
          {busy ? "Saving…" : openSession ? "Check out" : "Check in"}
        </SimsActionButton>
      </td>
    </tr>
  );
}
