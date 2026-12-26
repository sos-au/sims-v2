"use client";

/**
 * Tour EOIs — the EOI centre's (Melbourne's) tour expressions of interest next
 * to SIMS. Port of the SIMS v1 Tour EOIs page.
 *
 * "Sevadars" lists every active sevadar of the EOI centre with their EOI (if
 * any), plus EOIs not linked to one, filterable by EOI status, seva area,
 * attendance, last tour seva, gender, age and the EOI answers; a row expands to
 * show every answer. "By area" is the Satsang-area completion breakdown. EOIs
 * are pulled from the tour EOI system by the backend on a schedule (plus a
 * manual "Refresh now" for `tour_eoi.sync` holders). Gated by `tour_eoi.read`
 * for the EOI centre. The EOI centre is fixed by the backend, so the centre
 * switcher does not apply.
 */
import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  SectionSurface as SimsSectionSurface,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { Icon } from "@/components/icon";
import { Badge, roleLabel } from "@/components/primitives";
import { Can } from "@/components/can";
import { Pagination } from "@/components/pagination";
import { FilterSelect } from "@/components/filter-select";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  hasCoordinatorTourAccess,
  isNationalTourPlanner,
  mayAllocateTour,
  tourAccessKey,
  tourHosts,
  type TourHost,
} from "@/lib/tour-allocation";
import { TourHostAccess } from "@/components/tour-host-access";
import type {
  TourEoiAreaCoverage,
  TourEoiCoverage,
  TourEoiExistingSeva,
  TourEoiLastTourSeva,
  TourEoiQuestion,
  TourEoiRowSubmission,
  TourEoiSevadarRow,
  TourEoiStatus,
  TourEoiTourSeva,
} from "@/lib/api-types";
import {
  useRefreshTourEoi,
  useTourEoiCoverage,
  useTourEoiSevadars,
  type TourEoiAttendanceDay,
  type TourEoiEoiFilter,
  type TourEoiGender,
  type TourEoiSevaCategory,
  type TourEoiSort,
} from "@/lib/tour-eoi-api";
import {
  AGE_BAND_OPTS,
  AGE_MAX,
  ATTENDANCE_DAY_OPTS,
  ATTENDANCE_MAX,
  ATTENDANCE_OP_OPTS,
  ATTENDANCE_PERIOD_OPTS,
  AVAILABILITY_OPTS,
  DEFAULT_CENTRE_NAME,
  EOI_SEGMENTS,
  GENDER_OPTS,
  EOI_PEOPLE_PAGE_SIZE,
  MATCH_OPTS,
  SEVA_CATEGORY_OPTS,
  SORT_OPTS,
  ageApplied,
  ageGenderLabel,
  ageParams,
  answerEntries,
  answerFilterOptions,
  answerParams,
  attendanceApplied,
  attendanceBounds,
  attendanceParams,
  attendancePeriodParams,
  attendancePeriodText,
  attendanceUnit,
  autoSyncLabel,
  coveragePercent,
  formatAnswerValue,
  formatCentreDate,
  formatCentreDateTime,
  ineligibleNote,
  lastTourSevaView,
  legacyIdLabel,
  matchMeta,
  mayManageTourEoiFeed,
  runSummary,
  runTriggerLabel,
  segmentCount,
  sevaLabel,
  sevaPath,
  syncBadge,
  wasEdited,
  type AttendanceOp,
} from "@/lib/tour-eoi";
import { formatDisplayDate } from "@/lib/utils";

// The backend rejects longer searches with a 422 (`Query(max_length=100)`).
const SEARCH_MAX_LENGTH = 100;
const DANGER_INK = "oklch(0.46 0.14 25)";
const WARN_INK = "oklch(0.46 0.12 60)";

/** One compact line under the page title; errors and warnings get their own line. */
function SyncLine({ status }: { status: TourEoiStatus }) {
  const badge = syncBadge(status);
  const run = status.last_run;
  return (
    <div className="col" style={{ gap: 4, marginTop: 8, gridColumn: "1 / -1" }}>
      <div
        className="row"
        style={{ gap: 8, flexWrap: "wrap", fontSize: 12.5 }}
        title={runSummary(run)}
      >
        <Badge kind={badge.kind}>{badge.label}</Badge>
        <span className="muted">
          {status.last_success_at
            ? `Last synced ${formatCentreDateTime(status.last_success_at)}`
            : "No successful sync yet"}
          {" · "}
          {autoSyncLabel(status)}
          {status.running && " · A sync is in progress"}
        </span>
      </div>
      {run && run.status === "FAILED" && (
        <div style={{ fontSize: 12.5, color: DANGER_INK }}>
          Last attempt ({runTriggerLabel(run)},{" "}
          {formatCentreDateTime(run.finished_at ?? run.started_at)}) failed
          {status.consecutive_failures > 1 &&
            ` — ${status.consecutive_failures} failures in a row`}
          {run.error && (
            <>
              : <b>{run.error}</b>
            </>
          )}
        </div>
      )}
      {run?.warning && (
        <div style={{ fontSize: 12.5, color: WARN_INK }}>
          <b>Warning:</b> {run.warning}
        </div>
      )}
    </div>
  );
}

function AreaBreakdown({
  data,
  centreName,
  isLoading,
  isError,
  onRetry,
  onViewArea,
}: {
  data: TourEoiCoverage | undefined;
  centreName: string;
  isLoading: boolean;
  isError: boolean;
  onRetry: () => void;
  onViewArea?: (area: string, eoi: TourEoiEoiFilter) => void;
}) {
  let content: React.ReactNode;
  if (isLoading) {
    content = (
      <div
        className="faint"
        style={{ padding: "24px 0", textAlign: "center", fontSize: 13 }}
      >
        Calculating area coverage…
      </div>
    );
  } else if (isError || !data) {
    content = (
      <div style={{ padding: "20px 0", textAlign: "center" }}>
        <div className="faint" style={{ fontSize: 13 }}>
          Could not load the Satsang area breakdown.
        </div>
        <SimsActionButton
          type="button"
          className="btn btn-ghost btn-sm"
          style={{ marginTop: 10 }}
          onClick={onRetry}
        >
          Retry
        </SimsActionButton>
      </div>
    );
  } else if (!data.status.last_success_at) {
    content = (
      <div
        className="faint"
        style={{ padding: "20px 0", textAlign: "center", fontSize: 13 }}
      >
        Run the first successful Tour EOI sync to calculate submission coverage.
      </div>
    );
  } else if (data.satsang_areas.length === 0) {
    content = (
      <div
        className="faint"
        style={{ padding: "20px 0", textAlign: "center", fontSize: 13 }}
      >
        No active Satsang area assignments were found for {centreName}.
      </div>
    );
  } else {
    content = (
      <div style={{ overflowX: "auto", margin: "0 -18px -14px" }}>
        <SimsRecordsTable className="tbl" style={{ minWidth: 640 }}>
          <thead>
            <tr>
              <th>Satsang area</th>
              <th>EOIs received</th>
              <th>Not submitted</th>
              {onViewArea && <th aria-label="Open the list for this area" />}
            </tr>
          </thead>
          <tbody>
            {data.satsang_areas.map((row: TourEoiAreaCoverage) => (
              <tr key={row.area} style={{ cursor: "default" }}>
                <td>
                  <b>{row.area}</b>
                </td>
                <td style={{ minWidth: 220 }}>
                  <div
                    className="row"
                    style={{ gap: 10, alignItems: "center" }}
                  >
                    <b className="tnum" style={{ whiteSpace: "nowrap" }}>
                      {row.submitted.toLocaleString()} of{" "}
                      {row.total.toLocaleString()}
                    </b>
                    <progress
                      value={row.submitted}
                      max={Math.max(row.total, 1)}
                      aria-label={`${row.area}: ${row.submitted} of ${row.total} submitted`}
                      style={{ width: 92, accentColor: "var(--indigo)" }}
                    />
                    <span className="faint tnum" style={{ fontSize: 12 }}>
                      {coveragePercent(row)}%
                    </span>
                  </div>
                </td>
                <td>
                  <Badge kind={row.missing === 0 ? "ok" : "warn"}>
                    {row.missing.toLocaleString()}
                  </Badge>
                </td>
                {onViewArea && (
                  <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                    <SimsActionButton
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => onViewArea(row.area, "all")}
                    >
                      View all
                    </SimsActionButton>{" "}
                    <SimsActionButton
                      type="button"
                      className="btn btn-ghost btn-sm"
                      disabled={row.missing === 0}
                      onClick={() => onViewArea(row.area, "not_submitted")}
                    >
                      View missing
                      <Icon
                        name="chevRight"
                        style={{ width: 14, height: 14 }}
                      />
                    </SimsActionButton>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </SimsRecordsTable>
      </div>
    );
  }

  return (
    <SimsSectionSurface
      className="card card-pad"
      aria-labelledby="satsang-coverage-title"
      style={{ marginBottom: 16 }}
    >
      <div
        className="row"
        style={{ gap: 16, justifyContent: "space-between", flexWrap: "wrap" }}
      >
        <div>
          <h2
            id="satsang-coverage-title"
            style={{ fontSize: 16, fontWeight: 800 }}
          >
            Satsang EOI breakdown
          </h2>
          <p className="faint" style={{ marginTop: 3, fontSize: 12.5 }}>
            Active sevadars by Satsang area.
            {onViewArea
              ? " Open an area to see its sevadars in the list."
              : " Counts include sevadars who have not submitted an EOI."}
          </p>
        </div>
        <span
          className="faint"
          style={{ fontSize: 11.5, maxWidth: 360, textAlign: "right" }}
        >
          A person assigned to more than one Satsang area is counted in each
          area.
        </span>
      </div>
      <div style={{ marginTop: 14 }}>{content}</div>
    </SimsSectionSurface>
  );
}

function Availability({ sub }: { sub: TourEoiRowSubmission }) {
  if (sub.availability === "yes") {
    return (
      <Badge kind="ok">
        <Icon name="check" /> All dates
      </Badge>
    );
  }
  if (sub.availability === "no")
    return <Badge kind="danger">Not available</Badge>;
  // Contract: null = dates not recorded; [] = every date answered as available.
  const dates = sub.unavailable_dates;
  if (sub.availability === "partial") {
    return (
      <span style={{ fontSize: 12.5, color: "var(--ink-soft)" }}>
        <b style={{ color: WARN_INK }}>Unavailable:</b>{" "}
        {!dates ? (
          <span className="faint">dates not recorded</span>
        ) : dates.length === 0 ? (
          <span className="faint">none</span>
        ) : (
          dates.join(", ")
        )}
      </span>
    );
  }
  // No overall answer, but date answers can still be on record (old date-only
  // submissions) — show them instead of hiding them behind "Not recorded".
  if (dates && dates.length > 0) {
    return (
      <span style={{ fontSize: 12.5, color: "var(--ink-soft)" }}>
        <b style={{ color: WARN_INK }}>Unavailable:</b> {dates.join(", ")}
      </span>
    );
  }
  return (
    <span className="faint" style={{ fontSize: 12.5 }}>
      Not recorded
    </span>
  );
}

function DateBox({
  value,
  onChange,
  label,
}: {
  value: string;
  onChange: (v: string) => void;
  label: string;
}) {
  return (
    <input
      type="date"
      aria-label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      style={{
        border: "1px solid var(--line)",
        borderRadius: 8,
        padding: "5px 8px",
        fontSize: 12.5,
        fontWeight: 600,
        background: "var(--filter-surface, var(--paper-2))",
        color: "var(--ink)",
        outline: "none",
      }}
    />
  );
}

function Attendance12Months({
  count,
  day,
}: {
  count: number | null | undefined;
  day: string;
}) {
  if (count == null) return <span className="faint">—</span>;
  return (
    <span style={{ fontSize: 13, whiteSpace: "nowrap" }}>
      <b className="tnum">{count}</b> {attendanceUnit(day, count)}
    </span>
  );
}

function ExistingSeva({
  assignments,
}: {
  assignments: TourEoiExistingSeva[] | null | undefined;
}) {
  if (assignments == null) return <span className="faint">—</span>;
  if (assignments.length === 0)
    return (
      <span className="faint" style={{ fontSize: 12.5 }}>
        None
      </span>
    );
  return (
    <div className="col" style={{ gap: 4, alignItems: "flex-start" }}>
      {assignments.map((seva) => (
        <div
          key={`${seva.category ?? ""}|${seva.area ?? ""}|${seva.sub_area ?? ""}|${seva.role}`}
          title={sevaPath(seva)}
          style={{ fontSize: 12.5, color: "var(--ink)", lineHeight: 1.3 }}
        >
          <b>{sevaLabel(seva)}</b>
          {seva.role !== "SEVADAR" && (
            <div className="faint" style={{ fontSize: 11.5 }}>
              {roleLabel(seva.role)}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

function LastTourSeva({
  seva,
  hidden,
}: {
  seva: TourEoiLastTourSeva | null | undefined;
  hidden: boolean;
}) {
  if (hidden) return <span className="faint">—</span>;
  if (!seva)
    return (
      <span className="faint" style={{ fontSize: 12.5 }}>
        None
      </span>
    );
  const view = lastTourSevaView(seva);
  const role = seva.role !== "SEVADAR" ? roleLabel(seva.role) : null;
  return (
    <div title={view.title} style={{ fontSize: 12.5, lineHeight: 1.3 }}>
      <b>{view.area}</b>
      {view.sub && <span className="muted"> · {view.sub}</span>}
      <div className="faint" style={{ fontSize: 11.5 }}>
        {[view.when, role].filter(Boolean).join(" · ")}
      </div>
    </div>
  );
}

function TourSevaHistory({
  history,
  latest,
  hidden,
}: {
  history: TourEoiTourSeva[] | null | undefined;
  latest: TourEoiLastTourSeva | null | undefined;
  hidden: boolean;
}) {
  if (hidden || !history?.length) {
    return <LastTourSeva hidden={hidden} seva={history ? null : latest} />;
  }
  return (
    <div className="col" style={{ gap: 6 }}>
      {history.map((seva) => {
        const view = lastTourSevaView(seva);
        const role = seva.role !== "SEVADAR" ? roleLabel(seva.role) : null;
        const start = formatDisplayDate(seva.start_date);
        const end = formatDisplayDate(seva.end_date);
        const dates =
          start && end && start !== end ? `${start} – ${end}` : (start ?? end);
        return (
          <div key={seva.id} title={view.title} style={{ fontSize: 12.5 }}>
            <b>{view.area}</b>
            {view.sub && <span className="muted"> · {view.sub}</span>}
            <div className="faint" style={{ fontSize: 11.5 }}>
              {[
                seva.event,
                view.when === seva.event ? null : view.when,
                dates,
                role,
              ]
                .filter(Boolean)
                .join(" · ")}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function EoiCell({ sub }: { sub: TourEoiRowSubmission | null | undefined }) {
  if (!sub) return <Badge kind="warn">Not submitted</Badge>;
  const match = matchMeta(sub.match_status);
  return (
    <div className="col" style={{ gap: 3, alignItems: "flex-start" }}>
      <span
        title={`Submitted ${formatCentreDateTime(sub.remote_submitted_at)}`}
      >
        <Badge kind="ok">
          <Icon name="check" /> Submitted
        </Badge>
      </span>
      <span className="faint" style={{ fontSize: 11.5, whiteSpace: "nowrap" }}>
        {formatCentreDate(sub.remote_submitted_at)}
        {wasEdited(sub) && " · edited"}
      </span>
      {sub.match_status !== "MATCHED" && (
        <span title={match.hint}>
          <Badge kind={match.kind}>{match.label}</Badge>
        </span>
      )}
    </div>
  );
}

function AnswersPanel({
  row,
  questions,
}: {
  row: TourEoiSevadarRow;
  questions: TourEoiQuestion[];
}) {
  const sub = row.submission;
  if (!sub) {
    return (
      <div className="faint" style={{ fontSize: 13 }}>
        No EOI submitted yet.
      </div>
    );
  }
  if (sub.answers == null) {
    return (
      <div className="faint" style={{ fontSize: 13 }}>
        Answers will appear here after the next sync from the tour EOI system.
      </div>
    );
  }
  return (
    <dl
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fill, minmax(320px, 1fr))",
        gap: "10px 28px",
        margin: 0,
      }}
    >
      {answerEntries(sub.answers, questions).map((e) => {
        const text = formatAnswerValue(e.value);
        return (
          <div key={e.id} style={{ minWidth: 0 }}>
            <dt className="muted" style={{ fontSize: 12, lineHeight: 1.35 }}>
              {e.prompt}
            </dt>
            <dd
              style={{
                margin: "2px 0 0",
                fontSize: 13,
                fontWeight: 600,
                color: e.value === false ? DANGER_INK : "var(--ink)",
                whiteSpace: "pre-wrap",
                overflowWrap: "anywhere",
              }}
            >
              {text ?? <span className="faint">No answer</span>}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

function AnswerFilter({
  question,
  value,
  onChange,
}: {
  question: TourEoiQuestion;
  value: string;
  onChange: (v: string) => void;
}) {
  return (
    <label
      className="col"
      style={{ gap: 5, minWidth: 0, fontSize: 12, color: "var(--ink-mute)" }}
    >
      <span
        title={question.prompt}
        style={{
          fontWeight: 600,
          lineHeight: 1.35,
          display: "-webkit-box",
          WebkitLineClamp: 2,
          WebkitBoxOrient: "vertical",
          overflow: "hidden",
        }}
      >
        {question.prompt}
      </span>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        style={{
          border: "1px solid var(--line)",
          borderRadius: 8,
          padding: "5px 9px",
          fontSize: 12.5,
          fontWeight: 600,
          color: value
            ? "var(--filter-accent, var(--indigo-700))"
            : "var(--ink-soft)",
          background: value
            ? "var(--filter-accent-soft, var(--indigo-tint))"
            : "var(--filter-surface, var(--paper-2))",
          borderColor: value
            ? "var(--filter-border, var(--indigo))"
            : "var(--line)",
          outline: "none",
          cursor: "pointer",
          maxWidth: 260,
        }}
      >
        <option value="">Any answer</option>
        {answerFilterOptions(question).map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function NumberBox({
  value,
  onChange,
  label,
  max = ATTENDANCE_MAX,
}: {
  value: string;
  onChange: (v: string) => void;
  label: string;
  max?: number;
}) {
  return (
    <input
      type="number"
      inputMode="numeric"
      min={0}
      max={max}
      aria-label={label}
      value={value}
      onChange={(e) =>
        onChange(e.target.value.replace(/[^0-9]/g, "").slice(0, 4))
      }
      style={{
        width: 64,
        border: "1px solid var(--line)",
        borderRadius: 8,
        padding: "5px 8px",
        fontSize: 12.5,
        fontWeight: 600,
        background: "var(--filter-surface, var(--paper-2))",
        color: "var(--ink)",
        outline: "none",
      }}
    />
  );
}

function EmptyRow({
  columns,
  title,
  body,
  action,
}: {
  columns: number;
  title: string;
  body: string;
  action?: React.ReactNode;
}) {
  return (
    <tr style={{ cursor: "default" }}>
      <td
        colSpan={columns}
        style={{ textAlign: "center", padding: "40px 20px" }}
      >
        <div style={{ fontWeight: 700, color: "var(--ink)", fontSize: 14 }}>
          {title}
        </div>
        <div className="faint" style={{ fontSize: 13, marginTop: 4 }}>
          {body}
        </div>
        {action && <div style={{ marginTop: 12 }}>{action}</div>}
      </td>
    </tr>
  );
}

export default function TourEoiPage() {
  const { user, isTourOnly } = useCurrentUser();
  const accessKey = user ? tourAccessKey(user) : "";
  if (user && hasCoordinatorTourAccess(user) && !isNationalTourPlanner(user)) {
    return (
      <TourHostAccess
        accessKey={accessKey}
        defaultReport={
          isTourOnly ? undefined : (
            <TourEoiReport key={accessKey} accessKey={accessKey} />
          )
        }
      >
        {(hosts) => (
          <CoordinatorReport
            key={accessKey}
            hosts={hosts}
            accessKey={accessKey}
            allowDefault={!isTourOnly}
          />
        )}
      </TourHostAccess>
    );
  }
  return <TourEoiReport key={accessKey} accessKey={accessKey} />;
}

function CoordinatorReport({
  hosts,
  accessKey,
  allowDefault,
}: {
  hosts: TourHost[];
  accessKey: string;
  allowDefault: boolean;
}) {
  const [selected, setSelected] = React.useState<TourHost | "default">(
    allowDefault ? "default" : hosts[0],
  );
  const host =
    selected === "default" && allowDefault
      ? undefined
      : selected !== "default" && hosts.includes(selected)
        ? selected
        : hosts[0];
  return (
    <TourEoiReport
      key={host ?? "default"}
      host={host}
      accessKey={accessKey}
      hostPicker={
        (allowDefault || hosts.length > 1) && (
          <label>
            Tour host{" "}
            <select
              value={host ?? "default"}
              onChange={(event) =>
                setSelected(event.target.value as TourHost | "default")
              }
            >
              {allowDefault && (
                <option value="default">Default EOI feed</option>
              )}
              {hosts.map((slug) => (
                <option key={slug} value={slug}>
                  {tourHosts[slug].name}
                </option>
              ))}
            </select>
          </label>
        )
      }
    />
  );
}

function TourEoiReport({
  host,
  accessKey,
  hostPicker,
}: {
  host?: TourHost;
  accessKey: string;
  hostPicker?: React.ReactNode;
}) {
  const {
    user,
    can,
    canInCentre,
    isTourOnly,
    isLoading: meLoading,
  } = useCurrentUser();
  const allowed = can("tour_eoi.read");
  const [view, setView] = React.useState<"list" | "areas">("list");
  const [q, setQ] = React.useState("");
  const [eoi, setEoi] = React.useState<TourEoiEoiFilter>("all");
  const [matchStatus, setMatchStatus] = React.useState("");
  const [availability, setAvailability] = React.useState("");
  const [sevaCategory, setSevaCategory] = React.useState<
    "" | TourEoiSevaCategory
  >("");
  const [sevaArea, setSevaArea] = React.useState("");
  const [sevaSubArea, setSevaSubArea] = React.useState("");
  const [attendanceDay, setAttendanceDay] = React.useState("");
  const [attendancePeriod, setAttendancePeriod] = React.useState("");
  const [attendanceFrom, setAttendanceFrom] = React.useState("");
  const [attendanceTo, setAttendanceTo] = React.useState("");
  const [attendanceOp, setAttendanceOp] = React.useState<AttendanceOp>("");
  const [attendanceA, setAttendanceA] = React.useState("");
  const [attendanceB, setAttendanceB] = React.useState("");
  const [lastTour, setLastTour] = React.useState("");
  const [gender, setGender] = React.useState("");
  const [ageBand, setAgeBand] = React.useState("");
  const [ageFrom, setAgeFrom] = React.useState("");
  const [ageTo, setAgeTo] = React.useState("");
  const [answerFilters, setAnswerFilters] = React.useState<
    Record<string, string>
  >({});
  const [showAnswerFilters, setShowAnswerFilters] = React.useState(false);
  const [sort, setSort] = React.useState<TourEoiSort>("name");
  const [page, setPage] = React.useState(0);
  const [expanded, setExpanded] = React.useState<Set<string>>(() => new Set());

  // Typed inputs (search, attendance numbers) settle before they hit the API.
  const typed = JSON.stringify([q, attendanceA, attendanceB, ageFrom, ageTo]);
  const [debouncedTyped, setDebouncedTyped] = React.useState(typed);
  React.useEffect(() => {
    const t = setTimeout(() => setDebouncedTyped(typed), 300);
    return () => clearTimeout(t);
  }, [typed]);
  const [search, debouncedA, debouncedB, debouncedAgeFrom, debouncedAgeTo] =
    JSON.parse(debouncedTyped) as [string, string, string, string, string];

  const bounds = attendanceBounds(attendanceOp, debouncedA, debouncedB);
  const period = attendancePeriodParams(
    attendancePeriod,
    attendanceFrom,
    attendanceTo,
  );
  const age = ageParams(ageBand, debouncedAgeFrom, debouncedAgeTo);
  const answers = answerParams(answerFilters);

  // Adjusting state during render (React-sanctioned pattern) instead of an
  // effect: back to the first page whenever a filter actually changes.
  const filterKey = JSON.stringify([
    search,
    eoi,
    matchStatus,
    availability,
    sevaCategory,
    sevaArea,
    sevaSubArea,
    attendanceDay,
    period,
    bounds,
    lastTour,
    gender,
    age,
    answers,
    sort,
  ]);
  const [prevFilterKey, setPrevFilterKey] = React.useState(filterKey);
  if (filterKey !== prevFilterKey) {
    setPrevFilterKey(filterKey);
    setPage(0);
  }

  const list = useTourEoiSevadars({
    host,
    accessKey,
    search,
    eoi,
    matchStatus: matchStatus || undefined,
    availability: availability || undefined,
    sevaCategory: sevaCategory || undefined,
    sevaArea: sevaArea || undefined,
    sevaSubArea: sevaSubArea || undefined,
    attendanceDay: (attendanceDay || "all") as TourEoiAttendanceDay,
    ...period,
    ...attendanceParams(bounds),
    lastTour: lastTour || undefined,
    gender: (gender || undefined) as TourEoiGender | undefined,
    ...age,
    answers,
    sort,
    offset: page * EOI_PEOPLE_PAGE_SIZE,
    limit: EOI_PEOPLE_PAGE_SIZE,
    enabled: allowed,
  });
  const coverage = useTourEoiCoverage({ enabled: allowed, host, accessKey });
  const refresh = useRefreshTourEoi();

  // placeholderData only covers a pending request: once a filter/page request
  // fails, `data` is undefined. Keep the last good response so the status line,
  // Refresh button, filters and pager stay usable while the error shows.
  const [lastGood, setLastGood] = React.useState(list.data);
  if (list.data && list.data !== lastGood) setLastGood(list.data);
  const shown = list.data ?? lastGood;

  const isLoading = list.isLoading;
  const isFetching = list.isFetching;
  // placeholderData keeps the previous response on screen while a new search/page
  // loads; it must not drive the count or the "nothing found" empty states.
  const placeholderPending = list.isPlaceholderData && list.isFetching;
  const loadFailed = list.isError && !list.data;
  const rows = list.data?.items ?? [];
  const total = shown?.total ?? 0;
  const counts = shown?.counts;
  const status = shown?.status ?? coverage.data?.status;
  const questions = React.useMemo(
    () => shown?.questions ?? [],
    [shown?.questions],
  );
  const filterQuestions = questions.filter((question) => question.active);
  const neverSynced = !!status && !status.last_success_at;
  // The backend fixes the EOI centre; show its own name.
  const eoiCentre = shown?.centre ?? coverage.data?.centre;
  const centreName =
    eoiCentre?.name ?? (host ? tourHosts[host].name : DEFAULT_CENTRE_NAME);
  const canViewProfile =
    !!eoiCentre && canInCentre("sevadar.read", eoiCentre.id);
  const applicantsOnly = isTourOnly || (!!host && !canViewProfile);
  const columns = applicantsOnly ? 4 : 7;
  const peopleLabel = applicantsOnly ? "applicants" : "sevadars";

  const areaOptions = React.useMemo(
    () =>
      (coverage.data?.areas ?? [])
        .filter((option) => option.category === sevaCategory)
        .map((option) => ({ value: option.area, label: option.area })),
    [coverage.data?.areas, sevaCategory],
  );
  const subAreaOptions = React.useMemo(
    () =>
      (coverage.data?.sub_areas ?? [])
        .filter(
          (option) =>
            option.category === sevaCategory && option.area === sevaArea,
        )
        .map((option) => ({ value: option.sub_area, label: option.sub_area })),
    [coverage.data?.sub_areas, sevaCategory, sevaArea],
  );
  // An area drops out of the catalog once its last active seva ends; clear the
  // filter rather than keep applying one the dropdown can no longer show.
  if (
    coverage.data &&
    sevaArea &&
    !areaOptions.some((option) => option.value === sevaArea)
  ) {
    setSevaArea("");
  }
  if (
    coverage.data &&
    sevaSubArea &&
    !subAreaOptions.some((option) => option.value === sevaSubArea)
  ) {
    setSevaSubArea("");
  }
  const lastTourOptions = React.useMemo(
    () => [
      { value: "any", label: "Any tour seva" },
      { value: "none", label: "No tour seva" },
      ...(shown?.last_tour_areas ?? []).map((area) => ({
        value: area,
        label: area,
      })),
    ],
    [shown?.last_tour_areas],
  );

  // A sync can remove rows; step back if the current page no longer exists.
  if (list.data && page > 0 && page * EOI_PEOPLE_PAGE_SIZE >= total) {
    setPage(Math.max(0, Math.ceil(total / EOI_PEOPLE_PAGE_SIZE) - 1));
  }

  if (meLoading) return null;

  if (!allowed) {
    return (
      <SimsSurface
        className="card card-pad"
        style={{ maxWidth: 520, margin: "40px auto", textAlign: "center" }}
      >
        <Icon
          name="tour"
          style={{ width: 28, height: 28, color: "var(--ink-faint)" }}
        />
        <h1 style={{ fontSize: 18, fontWeight: 800, marginTop: 10 }}>
          Not authorized
        </h1>
        <p className="faint" style={{ marginTop: 6 }}>
          You need the <code>tour_eoi.read</code> permission to view{" "}
          {centreName} tour EOIs.
        </p>
      </SimsSurface>
    );
  }

  const activeAnswerFilters = answers.length;
  const filtersActive = !!(
    search ||
    eoi !== "all" ||
    matchStatus ||
    availability ||
    sevaCategory ||
    sevaArea ||
    sevaSubArea ||
    attendanceApplied(bounds) ||
    period.attendancePeriod !== "12m" ||
    lastTour ||
    gender ||
    ageApplied(ageBand, debouncedAgeFrom, debouncedAgeTo) ||
    activeAnswerFilters
  );
  const anyControlSet =
    filtersActive || !!q || !!attendanceOp || !!attendancePeriod || !!ageBand;
  const clearFilters = () => {
    setQ("");
    setEoi("all");
    setMatchStatus("");
    setAvailability("");
    setSevaCategory("");
    setSevaArea("");
    setSevaSubArea("");
    setAttendanceOp("");
    setAttendanceA("");
    setAttendanceB("");
    setAttendancePeriod("");
    setAttendanceFrom("");
    setAttendanceTo("");
    setLastTour("");
    setGender("");
    setAgeBand("");
    setAgeFrom("");
    setAgeTo("");
    setAnswerFilters({});
  };
  const selectSevaCategory = (value: string) => {
    setSevaCategory(value as "" | TourEoiSevaCategory);
    setSevaArea("");
    setSevaSubArea("");
  };
  const selectSevaArea = (value: string) => {
    setSevaArea(value);
    setSevaSubArea("");
  };
  const viewArea = (area: string, eoiFilter: TourEoiEoiFilter) => {
    clearFilters();
    setShowAnswerFilters(false);
    setEoi(eoiFilter);
    setSevaCategory("Satsang");
    setSevaArea(area);
    setView("list");
  };
  const toggle = (key: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  const loadForbidden =
    (list.error as { response?: { status?: number } } | null)?.response
      ?.status === 403;

  return (
    <div className="page page-wide fade-in">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centreName} · Tour EOIs</div>
          <h1 className="title">{centreName} tour EOIs</h1>
          {status ? (
            <SyncLine status={status} />
          ) : (
            <p className="subtitle">
              Sevadars and their tour expressions of interest
            </p>
          )}
        </div>
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          {hostPicker}
          {mayManageTourEoiFeed(user) && (
            <Link className="btn btn-ghost" href="/settings/tour-eoi">
              Feed settings
            </Link>
          )}
          {mayAllocateTour(user) && (
            <Link className="btn btn-ghost" href="/tour-eoi/allocation">
              Allocate tour seva
            </Link>
          )}
          {!host && (
            <Can permission="tour_eoi.sync" centreId={eoiCentre?.id ?? null}>
              <SimsActionButton
                type="button"
                className="btn btn-primary"
                onClick={() => refresh.mutate()}
                disabled={refresh.isPending || !status?.configured}
                title={
                  status && !status.configured
                    ? "Tour EOI sync is not configured"
                    : undefined
                }
              >
                <Icon
                  name="refresh"
                  className={refresh.isPending ? "animate-spin" : undefined}
                />
                {refresh.isPending ? "Refreshing…" : "Refresh now"}
              </SimsActionButton>
            </Can>
          )}
        </div>
      </div>

      {loadFailed && loadForbidden ? (
        <SimsSurface
          className="card card-pad"
          style={{ maxWidth: 520, margin: "40px auto", textAlign: "center" }}
        >
          <Icon
            name="warning"
            style={{ width: 28, height: 28, color: "var(--ink-faint)" }}
          />
          <h2 style={{ fontSize: 16, fontWeight: 800, marginTop: 10 }}>
            No access to {centreName}
          </h2>
          <p className="faint" style={{ marginTop: 6 }}>
            Tour EOIs are only visible to users with access to the {centreName}{" "}
            centre.
          </p>
        </SimsSurface>
      ) : (
        <>
          {status?.stale && (status.last_success_at || status.last_run) && (
            <div
              className="row"
              role="status"
              style={{
                gap: 10,
                padding: "12px 14px",
                marginBottom: 16,
                borderRadius: 10,
                background: "oklch(0.97 0.05 85)",
                border: "1px solid oklch(0.8 0.12 75)",
                fontSize: 13.5,
                fontWeight: 600,
                color: "var(--ink)",
              }}
            >
              <Icon
                name="warning"
                style={{
                  width: 17,
                  height: 17,
                  flexShrink: 0,
                  color: "oklch(0.55 0.15 60)",
                }}
              />
              {status.last_success_at
                ? `Data may be out of date — last successful sync ${formatCentreDateTime(status.last_success_at)}`
                : "Data may be out of date — no successful sync yet"}
            </div>
          )}

          <div
            className="tabs"
            role="tablist"
            aria-label="Tour EOI view"
            style={{ marginBottom: 16 }}
          >
            <button
              type="button"
              role="tab"
              aria-selected={view === "list"}
              className={`tab${view === "list" ? " on" : ""}`}
              onClick={() => setView("list")}
            >
              {applicantsOnly ? "EOI applicants" : "Sevadars"}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={view === "areas"}
              className={`tab${view === "areas" ? " on" : ""}`}
              onClick={() => setView("areas")}
            >
              By area
            </button>
          </div>

          {view === "areas" ? (
            <AreaBreakdown
              data={coverage.data}
              centreName={centreName}
              isLoading={coverage.isLoading}
              isError={coverage.isError}
              onRetry={() => void coverage.refetch()}
              onViewArea={applicantsOnly ? undefined : viewArea}
            />
          ) : (
            <>
              {/* filters */}
              <SimsSurface
                className="card card-pad col"
                style={{ gap: 12, marginBottom: 16 }}
              >
                <div
                  className="row"
                  style={{ gap: 12, flexWrap: "wrap", alignItems: "center" }}
                >
                  <div
                    className="searchbar"
                    style={{ maxWidth: 320, flex: "1 1 240px" }}
                  >
                    <Icon name="search" />
                    <input
                      placeholder="Search name, initials or ID…"
                      value={q}
                      maxLength={SEARCH_MAX_LENGTH}
                      onChange={(e) => setQ(e.target.value)}
                    />
                  </div>
                  {!applicantsOnly && (
                    <div className="seg" role="group" aria-label="EOI status">
                      {EOI_SEGMENTS.map((s) => (
                        <button
                          key={s.value}
                          type="button"
                          className={eoi === s.value ? "on" : ""}
                          aria-pressed={eoi === s.value}
                          onClick={() => setEoi(s.value)}
                        >
                          {s.label}
                          {counts && (
                            <span
                              className="tnum"
                              style={{ marginLeft: 6, opacity: 0.7 }}
                            >
                              {segmentCount(counts, s.value).toLocaleString()}
                            </span>
                          )}
                        </button>
                      ))}
                    </div>
                  )}
                  <div style={{ marginLeft: "auto" }}>
                    <FilterSelect
                      label="Sort"
                      value={sort === "name" ? "" : sort}
                      onChange={(v) => setSort((v || "name") as TourEoiSort)}
                      options={SORT_OPTS.filter(
                        (o) =>
                          o.value !== "name" &&
                          (!applicantsOnly || o.value !== "attendance"),
                      )}
                      allLabel="Name"
                    />
                  </div>
                </div>

                <div
                  className="row"
                  style={{ gap: 10, flexWrap: "wrap", alignItems: "center" }}
                >
                  {!applicantsOnly && (
                    <>
                      <FilterSelect
                        label="Seva"
                        value={sevaCategory}
                        onChange={selectSevaCategory}
                        options={SEVA_CATEGORY_OPTS}
                        allLabel="All seva"
                      />
                      <FilterSelect
                        label="Area"
                        value={sevaArea}
                        onChange={selectSevaArea}
                        options={areaOptions}
                        allLabel={
                          sevaCategory
                            ? `All ${sevaCategory} areas`
                            : "Choose seva first"
                        }
                        disabled={!sevaCategory || coverage.isLoading}
                      />
                      <FilterSelect
                        label="Sub area"
                        value={sevaSubArea}
                        onChange={setSevaSubArea}
                        options={subAreaOptions}
                        allLabel={
                          sevaArea
                            ? `All ${sevaArea} sub areas`
                            : "Choose area first"
                        }
                        disabled={!sevaArea || coverage.isLoading}
                      />
                      <FilterSelect
                        label="Last tour seva"
                        value={lastTour}
                        onChange={setLastTour}
                        options={lastTourOptions}
                      />
                    </>
                  )}
                  <FilterSelect
                    label="Availability"
                    value={availability}
                    onChange={setAvailability}
                    options={AVAILABILITY_OPTS}
                  />
                  <FilterSelect
                    label="Match"
                    value={matchStatus}
                    onChange={setMatchStatus}
                    options={MATCH_OPTS}
                  />
                  {!applicantsOnly && (
                    <FilterSelect
                      label="Gender"
                      value={gender}
                      onChange={setGender}
                      options={GENDER_OPTS}
                    />
                  )}
                </div>

                <div
                  className="row"
                  style={{ gap: 8, flexWrap: "wrap", alignItems: "center" }}
                >
                  {!applicantsOnly && (
                    <>
                      <FilterSelect
                        label="Age"
                        value={ageBand}
                        onChange={setAgeBand}
                        options={AGE_BAND_OPTS}
                      />
                      {ageBand === "custom" && (
                        <>
                          <NumberBox
                            value={ageFrom}
                            onChange={setAgeFrom}
                            label="Age from"
                            max={AGE_MAX}
                          />
                          <span className="muted" style={{ fontSize: 12.5 }}>
                            to
                          </span>
                          <NumberBox
                            value={ageTo}
                            onChange={setAgeTo}
                            label="Age to"
                            max={AGE_MAX}
                          />
                        </>
                      )}
                      <FilterSelect
                        label="Attendance"
                        value={attendancePeriod}
                        onChange={setAttendancePeriod}
                        options={ATTENDANCE_PERIOD_OPTS}
                        allLabel="Last 12 months"
                      />
                      {attendancePeriod === "custom" && (
                        <>
                          <DateBox
                            value={attendanceFrom}
                            onChange={setAttendanceFrom}
                            label="Attendance from date"
                          />
                          <span className="muted" style={{ fontSize: 12.5 }}>
                            to
                          </span>
                          <DateBox
                            value={attendanceTo}
                            onChange={setAttendanceTo}
                            label="Attendance to date"
                          />
                        </>
                      )}
                      <FilterSelect
                        label="Days"
                        value={attendanceDay}
                        onChange={setAttendanceDay}
                        options={ATTENDANCE_DAY_OPTS}
                        allLabel="All days"
                      />
                      <FilterSelect
                        label=""
                        value={attendanceOp}
                        onChange={(v) => setAttendanceOp(v as AttendanceOp)}
                        options={ATTENDANCE_OP_OPTS}
                        allLabel="Any count"
                      />
                      {attendanceOp && (
                        <>
                          <NumberBox
                            value={attendanceA}
                            onChange={setAttendanceA}
                            label="Attendance count"
                          />
                          {attendanceOp === "between" && (
                            <>
                              <span
                                className="muted"
                                style={{ fontSize: 12.5 }}
                              >
                                and
                              </span>
                              <NumberBox
                                value={attendanceB}
                                onChange={setAttendanceB}
                                label="Attendance upper count"
                              />
                            </>
                          )}
                          <span className="muted" style={{ fontSize: 12.5 }}>
                            {attendanceUnit(attendanceDay)}
                          </span>
                        </>
                      )}
                    </>
                  )}
                  <button
                    type="button"
                    className={`chip${showAnswerFilters || activeAnswerFilters ? " on" : ""}`}
                    style={{ marginLeft: "auto" }}
                    aria-expanded={showAnswerFilters}
                    onClick={() => setShowAnswerFilters((v) => !v)}
                    disabled={filterQuestions.length === 0}
                    title={
                      filterQuestions.length === 0
                        ? "EOI answers appear after the next sync from the tour EOI system"
                        : undefined
                    }
                  >
                    <Icon name="filter" />
                    EOI answers
                    {activeAnswerFilters ? ` (${activeAnswerFilters})` : ""}
                    <Icon
                      name="chevDown"
                      style={{
                        transform: showAnswerFilters
                          ? "rotate(180deg)"
                          : undefined,
                      }}
                    />
                  </button>
                  {anyControlSet && (
                    <SimsActionButton
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={clearFilters}
                    >
                      Clear filters
                    </SimsActionButton>
                  )}
                </div>

                {showAnswerFilters && filterQuestions.length > 0 && (
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns:
                        "repeat(auto-fill, minmax(240px, 1fr))",
                      gap: 14,
                      paddingTop: 12,
                      borderTop: "1px solid var(--line)",
                    }}
                  >
                    {filterQuestions.map((question) => (
                      <AnswerFilter
                        key={question.id}
                        question={question}
                        value={answerFilters[question.id] ?? ""}
                        onChange={(v) =>
                          setAnswerFilters((prev) => ({
                            ...prev,
                            [question.id]: v,
                          }))
                        }
                      />
                    ))}
                  </div>
                )}
              </SimsSurface>

              {neverSynced && (
                <div
                  className="faint"
                  role="status"
                  style={{ fontSize: 13, marginBottom: 12 }}
                >
                  {applicantsOnly
                    ? "No successful sync yet — submitted EOIs will appear after the first sync."
                    : "No successful sync yet — until one runs, every sevadar shows as not submitted."}
                </div>
              )}

              <div
                className="row"
                style={{
                  gap: 12,
                  marginBottom: 12,
                  flexWrap: "wrap",
                  alignItems: "center",
                }}
              >
                <div
                  style={{ fontSize: 14, color: "var(--ink)" }}
                  aria-live="polite"
                >
                  {loadFailed ? null : placeholderPending || isLoading ? (
                    <span className="faint">Loading…</span>
                  ) : (
                    <>
                      <b className="tnum" style={{ fontSize: 16 }}>
                        {total.toLocaleString()}
                      </b>{" "}
                      {applicantsOnly
                        ? total === 1
                          ? "applicant"
                          : "applicants"
                        : total === 1
                          ? "sevadar"
                          : "sevadars"}
                      {filtersActive ? " match these filters" : ""}
                      {!applicantsOnly && counts && eoi === "all" && (
                        <span className="muted" style={{ fontSize: 13 }}>
                          {" "}
                          · {counts.submitted.toLocaleString()} submitted ·{" "}
                          {counts.not_submitted.toLocaleString()} not submitted
                        </span>
                      )}
                    </>
                  )}
                </div>
                <Pagination
                  page={page}
                  pageSize={EOI_PEOPLE_PAGE_SIZE}
                  total={total}
                  isFetching={isFetching}
                  onPage={setPage}
                  style={{ marginLeft: "auto" }}
                />
              </div>

              <SimsSurface className="card" style={{ overflowX: "auto" }}>
                <SimsRecordsTable className="tbl">
                  <thead>
                    <tr>
                      <th>Name</th>
                      <th>EOI</th>
                      <th>Availability</th>
                      {!applicantsOnly && (
                        <>
                          <th>
                            Attendance (
                            {attendancePeriodText(
                              shown?.attendance_period,
                              shown?.attendance_from,
                              shown?.attendance_to,
                            )}
                            )
                          </th>
                          <th>Current seva</th>
                          <th>Tour Seva history</th>
                        </>
                      )}
                      <th aria-label="Show answers" />
                    </tr>
                  </thead>
                  <tbody>
                    {isLoading && (
                      <tr style={{ cursor: "default" }}>
                        <td
                          colSpan={columns}
                          style={{ textAlign: "center", padding: 32 }}
                        >
                          <span className="faint">Loading {peopleLabel}…</span>
                        </td>
                      </tr>
                    )}
                    {!isLoading && loadFailed && (
                      <EmptyRow
                        columns={columns}
                        title={`Could not load ${peopleLabel}`}
                        body="Something went wrong loading the list. Try again shortly."
                        action={
                          <div
                            className="row"
                            style={{ gap: 8, justifyContent: "center" }}
                          >
                            <SimsActionButton
                              type="button"
                              className="btn btn-ghost btn-sm"
                              onClick={() => void list.refetch()}
                              disabled={isFetching}
                            >
                              {isFetching ? "Retrying…" : "Retry"}
                            </SimsActionButton>
                            {filtersActive && (
                              <SimsActionButton
                                type="button"
                                className="btn btn-ghost btn-sm"
                                onClick={clearFilters}
                              >
                                Clear filters
                              </SimsActionButton>
                            )}
                          </div>
                        }
                      />
                    )}
                    {!isLoading &&
                      !loadFailed &&
                      !placeholderPending &&
                      rows.length === 0 &&
                      (filtersActive ? (
                        <EmptyRow
                          columns={columns}
                          title={`No matching ${peopleLabel}`}
                          body="No one matches these filters."
                          action={
                            <SimsActionButton
                              type="button"
                              className="btn btn-ghost btn-sm"
                              onClick={clearFilters}
                            >
                              Clear filters
                            </SimsActionButton>
                          }
                        />
                      ) : (
                        <EmptyRow
                          columns={columns}
                          title={`No ${peopleLabel}`}
                          body={
                            applicantsOnly
                              ? `There are no ${centreName} EOIs to show.`
                              : `There are no active ${centreName} sevadars or EOIs to show.`
                          }
                        />
                      ))}
                    {rows.map((row) => {
                      const open = expanded.has(row.key);
                      const sub = row.submission;
                      const hidden = row.attendance_12m == null;
                      const ageGender = ageGenderLabel(row);
                      return (
                        <React.Fragment key={row.key}>
                          <tr
                            onClick={() => toggle(row.key)}
                            aria-expanded={open}
                            style={
                              open
                                ? { background: "var(--indigo-tint2)" }
                                : undefined
                            }
                          >
                            <td>
                              <div
                                className="row"
                                style={{ gap: 8, flexWrap: "wrap" }}
                              >
                                {canViewProfile &&
                                row.sevadar_id &&
                                row.display_name ? (
                                  <Link
                                    href={`/sevadars/${row.sevadar_id}`}
                                    onClick={(e) => e.stopPropagation()}
                                    style={{
                                      fontWeight: 700,
                                      color: "var(--ink)",
                                    }}
                                  >
                                    {row.display_name}
                                  </Link>
                                ) : (
                                  <b style={{ color: "var(--ink-faint)" }}>
                                    {row.display_name ?? "—"}
                                  </b>
                                )}
                                {ageGender && (
                                  <span
                                    className="muted tnum"
                                    title="Age (from birth year) and gender in SIMS"
                                    style={{
                                      fontSize: 12.5,
                                      whiteSpace: "nowrap",
                                    }}
                                  >
                                    {ageGender}
                                  </span>
                                )}
                                {sub && (
                                  <span
                                    title="Initials entered on the EOI form"
                                    style={{
                                      fontSize: 11,
                                      fontWeight: 700,
                                      color: "var(--ink-mute)",
                                      background: "var(--paper-2)",
                                      border: "1px solid var(--line)",
                                      borderRadius: 5,
                                      padding: "0px 6px",
                                    }}
                                  >
                                    {sub.initials}
                                  </span>
                                )}
                                {sub && !sub.access_active && (
                                  <Badge
                                    kind="gray"
                                    dot="var(--danger)"
                                    style={{ fontSize: 10.5 }}
                                  >
                                    Access removed
                                  </Badge>
                                )}
                              </div>
                              <div
                                className="faint tnum"
                                style={{ fontSize: 11.5, marginTop: 2 }}
                              >
                                {legacyIdLabel(row)}
                              </div>
                              {!applicantsOnly && !row.eligible && (
                                <div
                                  className="faint"
                                  style={{ fontSize: 11.5, marginTop: 2 }}
                                >
                                  {ineligibleNote(row, centreName)}
                                </div>
                              )}
                            </td>
                            <td>
                              <EoiCell sub={sub} />
                            </td>
                            <td style={{ maxWidth: 300 }}>
                              {sub ? (
                                <Availability sub={sub} />
                              ) : (
                                <span className="faint">—</span>
                              )}
                            </td>
                            {!applicantsOnly && (
                              <>
                                <td>
                                  <Attendance12Months
                                    count={row.attendance_12m}
                                    day={shown?.attendance_day ?? "all"}
                                  />
                                </td>
                                <td style={{ minWidth: 160, maxWidth: 240 }}>
                                  <ExistingSeva
                                    assignments={row.existing_seva}
                                  />
                                </td>
                                <td style={{ minWidth: 150, maxWidth: 220 }}>
                                  <TourSevaHistory
                                    history={row.tour_seva_history}
                                    latest={row.last_tour_seva}
                                    hidden={hidden}
                                  />
                                </td>
                              </>
                            )}
                            <td style={{ width: 36, textAlign: "right" }}>
                              <SimsActionButton
                                type="button"
                                className="btn btn-ghost btn-sm"
                                aria-label={
                                  open ? "Hide EOI answers" : "Show EOI answers"
                                }
                                onClick={(e) => {
                                  e.stopPropagation();
                                  toggle(row.key);
                                }}
                                style={{ padding: 4 }}
                              >
                                <Icon
                                  name="chevDown"
                                  style={{
                                    width: 16,
                                    height: 16,
                                    transform: open
                                      ? "rotate(180deg)"
                                      : undefined,
                                    transition: "transform 120ms",
                                  }}
                                />
                              </SimsActionButton>
                            </td>
                          </tr>
                          {open && (
                            <tr
                              style={{
                                cursor: "default",
                                background: "var(--paper-2)",
                              }}
                            >
                              <td
                                colSpan={columns}
                                style={{ padding: "14px 18px 18px" }}
                              >
                                <div
                                  className="row"
                                  style={{
                                    gap: 12,
                                    marginBottom: 10,
                                    justifyContent: "space-between",
                                  }}
                                >
                                  <b style={{ fontSize: 13 }}>
                                    EOI answers
                                    {sub && (
                                      <span
                                        className="faint"
                                        style={{ fontWeight: 500 }}
                                      >
                                        {" "}
                                        · submitted{" "}
                                        {formatCentreDateTime(
                                          sub.remote_submitted_at,
                                        )}
                                        {wasEdited(sub) &&
                                          ` · updated ${formatCentreDateTime(sub.remote_updated_at)}`}
                                      </span>
                                    )}
                                  </b>
                                  {canViewProfile &&
                                    row.sevadar_id &&
                                    row.display_name && (
                                      <Link
                                        href={`/sevadars/${row.sevadar_id}`}
                                        className="row"
                                        style={{
                                          gap: 2,
                                          fontSize: 12.5,
                                          fontWeight: 600,
                                          color: "var(--indigo-700)",
                                          whiteSpace: "nowrap",
                                        }}
                                      >
                                        View sevadar
                                        <Icon
                                          name="chevRight"
                                          style={{ width: 14, height: 14 }}
                                        />
                                      </Link>
                                    )}
                                </div>
                                <AnswersPanel row={row} questions={questions} />
                              </td>
                            </tr>
                          )}
                        </React.Fragment>
                      );
                    })}
                  </tbody>
                </SimsRecordsTable>
              </SimsSurface>

              <Pagination
                page={page}
                pageSize={EOI_PEOPLE_PAGE_SIZE}
                total={total}
                isFetching={isFetching}
                onPage={setPage}
                style={{ marginTop: 16 }}
              />
            </>
          )}
        </>
      )}
    </div>
  );
}
