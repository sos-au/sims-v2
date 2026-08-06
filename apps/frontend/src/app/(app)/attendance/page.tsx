"use client";

/**
 * Attendance dashboard — aggregated seva attendance for the current centre over
 * a selectable period. Shows totals, a monthly breakdown, top sevadars, and a
 * by-seva-area split. Filterable by period (presets or custom range) + area.
 */
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { Can } from "@/components/can";
import { QrCheckIn } from "@/components/attendance/qr-check-in";
import { useCentre } from "@/components/centre-context";
import {
  downloadAttendanceCsv,
  downloadAttendanceRegisterCsv,
  useAttendanceDashboard,
} from "@/lib/attendance-api";
import type { MonthCount, SevadarCount } from "@/lib/api-types";
import { formatDisplayDate, getTodayIsoDate } from "@/lib/utils";
import { withTotpStepUp } from "@/lib/with-totp-step-up";

type Preset = "month" | "12m" | "year" | "all" | "custom";

const inputStyle: React.CSSProperties = {
  height: 34,
  padding: "0 10px",
  borderRadius: 9,
  border: "1px solid var(--line)",
  background: "var(--surface)",
  fontSize: 13,
  color: "var(--ink)",
};

const PRESETS: { key: Preset; label: string }[] = [
  { key: "month", label: "This month" },
  { key: "12m", label: "Last 12 months" },
  { key: "year", label: "This year" },
  { key: "all", label: "All time" },
  { key: "custom", label: "Custom" },
];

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
  if (p === "month")
    return {
      from: ymdUtc(
        new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 1)),
      ),
      to: today,
    };
  if (p === "year") return { from: `${now.getUTCFullYear()}-01-01`, to: today };
  return {
    from: ymdUtc(
      new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - 11, 1)),
    ),
    to: today,
  }; // 12m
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
function monthLabel(m: string): string {
  const [y, mo] = m.split("-");
  return `${MONTHS[Number(mo) - 1] ?? mo} ${y.slice(2)}`;
}

function urlParam(key: string, fallback: string): string {
  if (typeof window === "undefined") return fallback;
  return new URLSearchParams(window.location.search).get(key) ?? fallback;
}

export default function AttendanceDashboardPage() {
  const router = useRouter();
  const { centreId, centre } = useCentre();
  const [preset, setPreset] = React.useState<Preset>(
    () => urlParam("preset", "12m") as Preset,
  );
  const [customFrom, setCustomFrom] = React.useState(() =>
    urlParam("from", ""),
  );
  const [customTo, setCustomTo] = React.useState(() => urlParam("to", ""));
  const [category, setCategory] = React.useState(() =>
    urlParam("category", ""),
  );

  // Persist filters in the URL so leaving for a sevadar and coming back
  // (browser Back) restores them instead of resetting to defaults.
  React.useEffect(() => {
    const p = new URLSearchParams();
    if (preset !== "12m") p.set("preset", preset);
    if (preset === "custom") {
      if (customFrom) p.set("from", customFrom);
      if (customTo) p.set("to", customTo);
    }
    if (category) p.set("category", category);
    const qs = p.toString();
    router.replace(qs ? `/attendance?${qs}` : "/attendance", { scroll: false });
  }, [preset, customFrom, customTo, category, router]);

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
    category: category || null,
  });

  const total = data?.total_sessions ?? 0;
  const months = data?.by_month ?? [];
  const sevadars = data?.by_sevadar ?? [];

  const [downloading, setDownloading] = React.useState(false);
  const [downloadingRegister, setDownloadingRegister] = React.useState(false);

  async function handleDownloadCsv() {
    if (invalidRange) {
      toast.error("Start date must be on or before end date");
      return;
    }
    setDownloading(true);
    try {
      await withTotpStepUp(() =>
        downloadAttendanceCsv({
          centreId,
          from,
          to,
          category: category || null,
        }),
      );
    } catch {
      toast.error("Could not download CSV");
    } finally {
      setDownloading(false);
    }
  }

  async function handleDownloadRegisterCsv() {
    if (invalidRange) {
      toast.error("Start date must be on or before end date");
      return;
    }
    setDownloadingRegister(true);
    try {
      await withTotpStepUp(() =>
        downloadAttendanceRegisterCsv({
          centreId,
          from,
          to,
          category: category || null,
        }),
      );
    } catch {
      toast.error("Could not download register CSV");
    } finally {
      setDownloadingRegister(false);
    }
  }

  return (
    <div className="page page-wide fade-in">
      <div className="page-head">
        <div>
          <h1 className="title">Attendance</h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            Seva attendance{centre ? ` · ${centre.name}` : ""}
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

      <Can permission="attendance.write" centreId={centreId}>
        <Can permission="sevadar.read" centreId={centreId}>
          <QrCheckIn key={centreId ?? "no-centre"} />
        </Can>
      </Can>

      {/* filters */}
      <div className="card card-pad" style={{ marginBottom: 18 }}>
        <div
          className="row"
          style={{ gap: 8, flexWrap: "wrap", alignItems: "center" }}
        >
          {PRESETS.map((p) => (
            <button
              key={p.key}
              className={"chip" + (preset === p.key ? " on" : "")}
              onClick={() => setPreset(p.key)}
            >
              {p.label}
            </button>
          ))}
          {preset === "custom" && (
            <span className="row" style={{ gap: 6 }}>
              <input
                type="date"
                value={customFrom}
                onChange={(e) => setCustomFrom(e.target.value)}
                style={inputStyle}
              />
              <span className="faint">→</span>
              <input
                type="date"
                value={customTo}
                onChange={(e) => setCustomTo(e.target.value)}
                style={inputStyle}
              />
            </span>
          )}
          <span style={{ flex: 1 }} />
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            style={inputStyle}
          >
            <option value="">All categories</option>
            {(data?.categories ?? []).map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* headline stats */}
      <div
        className="row"
        style={{ gap: 14, flexWrap: "wrap", marginBottom: 18 }}
      >
        <Stat label="Total seva sessions" value={total.toLocaleString()} />
        <Stat
          label="Sevadars attended"
          value={(data?.distinct_sevadars ?? 0).toLocaleString()}
        />
        <Stat
          label="Period"
          value={
            invalidRange
              ? "Invalid range"
              : from
                ? `${formatDisplayDate(from) ?? "—"} → ${to ? (formatDisplayDate(to) ?? "—") : "now"}`
                : "All time"
          }
          small
        />
      </div>

      {/* monthly breakdown */}
      <div className="card card-pad" style={{ marginBottom: 18 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 14 }}>
          Monthly breakdown
        </h2>
        {isLoading ? (
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            Loading…
          </p>
        ) : months.length === 0 ? (
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            No attendance in this period.
          </p>
        ) : (
          <MonthBars data={months} />
        )}
      </div>

      {/* sevadars, broken down by month */}
      <SevadarMonthTable sevadars={sevadars} months={months} />
    </div>
  );
}

function Stat({
  label,
  value,
  small,
}: {
  label: string;
  value: React.ReactNode;
  small?: boolean;
}) {
  return (
    <div
      className="card card-pad"
      style={{ padding: "14px 18px", minWidth: 170, flex: "1 1 170px" }}
    >
      <div
        className="faint"
        style={{
          fontSize: 11,
          fontWeight: 700,
          textTransform: "uppercase",
          letterSpacing: "0.04em",
        }}
      >
        {label}
      </div>
      <div
        style={{
          fontSize: small ? 14 : 24,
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

function MonthBars({ data }: { data: MonthCount[] }) {
  const max = Math.max(1, ...data.map((d) => d.sessions));
  return (
    <div
      className="row"
      style={{
        gap: 6,
        alignItems: "flex-end",
        height: 180,
        overflowX: "auto",
        paddingBottom: 4,
      }}
    >
      {data.map((m) => (
        <div
          key={m.month}
          className="col"
          style={{ alignItems: "center", gap: 5, minWidth: 34, flexShrink: 0 }}
          title={`${monthLabel(m.month)}: ${m.sessions.toLocaleString()}`}
        >
          <div
            style={{ fontSize: 10, color: "var(--ink-faint)", fontWeight: 600 }}
          >
            {m.sessions}
          </div>
          <div
            style={{
              width: 22,
              height: Math.max(3, (m.sessions / max) * 128),
              background: "var(--indigo)",
              borderRadius: "4px 4px 0 0",
            }}
          />
          <div
            style={{
              fontSize: 9.5,
              color: "var(--ink-faint)",
              whiteSpace: "nowrap",
            }}
          >
            {monthLabel(m.month)}
          </div>
        </div>
      ))}
    </div>
  );
}

function SevadarMonthTable({
  sevadars,
  months,
}: {
  sevadars: SevadarCount[];
  months: MonthCount[];
}) {
  const cell: React.CSSProperties = {
    padding: "7px 10px",
    fontSize: 12.5,
    whiteSpace: "nowrap",
  };
  const num: React.CSSProperties = {
    ...cell,
    textAlign: "center",
    color: "var(--ink-soft)",
    fontVariantNumeric: "tabular-nums",
  };
  const head: React.CSSProperties = {
    position: "sticky",
    top: 0,
    background: "var(--surface)",
    borderBottom: "1px solid var(--line)",
    zIndex: 1,
  };
  return (
    <div className="card card-pad">
      <div
        className="row"
        style={{ justifyContent: "space-between", marginBottom: 12 }}
      >
        <h2 className="sec" style={{ fontSize: 14 }}>
          Sevadars
        </h2>
        {sevadars.length > 0 && (
          <span className="faint" style={{ fontSize: 12 }}>
            {sevadars.length.toLocaleString()} shown
          </span>
        )}
      </div>
      {sevadars.length === 0 ? (
        <p className="faint" style={{ fontSize: 13, margin: 0 }}>
          No attendance in this period.
        </p>
      ) : (
        <div style={{ overflow: "auto", maxHeight: 540 }}>
          <table
            style={{ borderCollapse: "collapse", width: "100%", minWidth: 460 }}
          >
            <thead>
              <tr>
                <th
                  style={{
                    ...cell,
                    ...head,
                    textAlign: "left",
                    color: "var(--ink-faint)",
                    fontWeight: 700,
                  }}
                >
                  Sevadar
                </th>
                {months.map((m) => (
                  <th
                    key={m.month}
                    style={{
                      ...num,
                      ...head,
                      fontWeight: 700,
                      color: "var(--ink-faint)",
                    }}
                  >
                    {monthLabel(m.month)}
                  </th>
                ))}
                <th
                  style={{
                    ...num,
                    ...head,
                    fontWeight: 800,
                    color: "var(--ink)",
                  }}
                >
                  Total
                </th>
              </tr>
            </thead>
            <tbody>
              {sevadars.map((s) => (
                <tr
                  key={s.sevadar_id}
                  style={{ borderBottom: "1px solid var(--line-soft)" }}
                >
                  <td style={cell}>
                    <Link
                      href={`/sevadars/${s.sevadar_id}`}
                      style={{ fontWeight: 600, color: "var(--ink)" }}
                    >
                      {s.name}
                    </Link>
                  </td>
                  {months.map((m) => (
                    <td key={m.month} style={num}>
                      {s.months[m.month] || ""}
                    </td>
                  ))}
                  <td style={{ ...num, fontWeight: 800, color: "var(--ink)" }}>
                    {s.sessions.toLocaleString()}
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
