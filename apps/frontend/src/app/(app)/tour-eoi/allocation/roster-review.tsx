import Link from "next/link";
import { useId, useState } from "react";
import { Icon } from "@/components/icon";
import { Badge, Field, inputStyle } from "@/components/primitives";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import type { AllocationAttendanceWindow } from "@/lib/tour-allocation-api";
import {
  AGE_BAND_OPTS,
  AGE_MAX,
  ATTENDANCE_OP_OPTS,
  ageParams,
  attendanceBounds,
  attendancePeriodText,
  attendanceUnit,
  type AttendanceOp,
} from "@/lib/tour-eoi";
import { ApplicantAvatar } from "./applicant-avatar";
import { tourRoleLabel, type TourHost } from "@/lib/tour-allocation";
import styles from "./workspace.module.css";

type Candidate = TourAllocationWorkspace["candidates"][number];
type Placement = TourAllocationWorkspace["assignments"][number];
export const initialFilters = {
  term: "",
  centre: "",
  availability: "",
  ageBand: "",
  ageMin: "",
  ageMax: "",
  attendance: "" as AttendanceOp | "unavailable",
  attendanceCount: "",
  attendanceUpper: "",
  current: "",
  previous: "",
  placement: "",
};
export type Filters = typeof initialFilters;
type Seva = NonNullable<Candidate["existing_seva"]>[number];

const missingAreaLabel = "Area not recorded";
export const lastTourSevaLabel = "Last Tour Seva";
export function attendanceWindowLabel(window: AllocationAttendanceWindow) {
  const period =
    window.period === "custom"
      ? attendancePeriodText("custom", window.from, window.to)
      : { "12m": "last 12 months", "6m": "last 6 months", "1m": "last month" }[
          window.period
        ];
  return `Attendance (${period})`;
}
function currentSevaLabel(s: Seva) {
  const area = s.area?.trim() || missingAreaLabel;
  const category = s.category?.trim();
  switch (category?.toLowerCase()) {
    case "satsang":
    case "sunday":
    case "sunday satsang":
      return area + " (Sunday)";
    case "property":
      return area + " (Property)";
    default:
      return category ? area + " (" + category + ")" : area;
  }
}
function lastTourAreas(
  c: Candidate,
): { value: string; label: string; year?: number }[] {
  if (!c.sevadar_id) return [{ value: "unmatched", label: "Unavailable" }];
  const history = c.tour_seva_history;
  if (!history) return [{ value: "unavailable", label: "Unavailable" }];
  if (!history.length) return [{ value: "none", label: "None recorded" }];
  return history.map(({ area, year }) => ({
    value: area ? "area:" + area : "missing-area",
    label: area || missingAreaLabel,
    year,
  }));
}
type Source = Pick<Candidate, "source_centre_name" | "source_location_slug">;
export function sourceKey(row: Source): string {
  // A host can store several source forms under the same SIMS centre ID/name.
  return (
    row.source_location_slug?.trim().toLowerCase() ||
    row.source_centre_name
      .trim()
      .toLowerCase()
      .replace(/[\s_]+/g, "-")
  );
}
export function sourceLabel(slug: string) {
  return slug
    .split("-")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}
export function sourceDisplayName(row: Source) {
  return row.source_location_slug
    ? sourceLabel(sourceKey(row))
    : row.source_centre_name;
}
function centreOptions(data: TourAllocationWorkspace) {
  const centres = new Map<
    string,
    { key: string; label: string; eligible: number; placements: number }
  >();
  function add(key: string, label: string) {
    const existing = centres.get(key);
    if (existing) return existing;
    const option = { key, label, eligible: 0, placements: 0 };
    centres.set(key, option);
    return option;
  }
  for (const slug of data.configured_sources) {
    const key = slug.trim().toLowerCase();
    if (key) add(key, sourceLabel(key));
  }
  function forRow(row: Source) {
    const key = sourceKey(row);
    return add(key, sourceDisplayName(row));
  }
  for (const row of data.candidates) forRow(row).eligible++;
  for (const row of data.assignments) forRow(row).placements++;
  return [...centres.values()].sort((a, b) => a.label.localeCompare(b.label));
}
export function reviewOptions(data: TourAllocationWorkspace) {
  const unique = (values: string[]) =>
    [...new Set(values)].sort((a, b) => a.localeCompare(b));
  const previous = data.candidates.flatMap(lastTourAreas);
  return {
    centres: centreOptions(data),
    current: unique(
      data.candidates.flatMap(
        (c) => currentSeva(c)?.map(currentSevaLabel) ?? [],
      ),
    ),
    previous: unique(
      previous.flatMap(({ value, label }) =>
        value.startsWith("area:") ? [label] : [],
      ),
    ),
    missingPreviousArea: previous.some(({ value }) => value === "missing-area"),
  };
}
function currentSeva(c: Candidate) {
  return c.sevadar_id ? (c.existing_seva ?? null) : null;
}
function matchesSeva(filter: string, c: Candidate) {
  if (!filter) return true;
  if (filter === "unmatched") return !c.sevadar_id;
  const recorded = currentSeva(c);
  if (filter === "unavailable") return recorded === null;
  if (recorded === null) return false;
  return filter === "none"
    ? !recorded.length
    : recorded.some((s) => "area:" + currentSevaLabel(s) === filter);
}
function recordedDays(c: Candidate) {
  return c.sevadar_id ? (c.attendance_12m ?? null) : null;
}
function applicantAge(c: Candidate) {
  return c.sevadar_id ? (c.age ?? null) : null;
}
// Roster comparisons are local: the EOI list API's 1,000-day bound does not apply.
const rosterAttendanceMax = Number.MAX_SAFE_INTEGER;
function rosterAttendanceBounds(f: Filters) {
  return f.attendance === "unavailable"
    ? null
    : attendanceBounds(
        f.attendance,
        f.attendanceCount,
        f.attendanceUpper,
        rosterAttendanceMax,
      );
}
function matchesAttendance(c: Candidate, f: Filters) {
  if (!f.attendance) return true;
  const days = recordedDays(c);
  if (f.attendance === "unavailable") return days === null;
  if (days === null) return false;
  const bounds = rosterAttendanceBounds(f);
  return (
    bounds !== null &&
    (bounds.min === undefined || days >= bounds.min) &&
    (bounds.max === undefined || days <= bounds.max)
  );
}
export function ageFilterFor({ ageBand, ageMin, ageMax }: Filters) {
  if (!ageBand) return () => true;
  if (ageBand === "unknown") return (age: number | null) => age === null;
  const custom =
    ageBand === "custom" ? ageParams(ageBand, ageMin, ageMax) : null;
  const band = AGE_BAND_OPTS.find((option) => option.value === ageBand);
  const min = custom?.ageMin ?? band?.min;
  const max = custom?.ageMax ?? band?.max;
  return (age: number | null) =>
    age !== null &&
    (min === undefined || age >= min) &&
    (max === undefined || age <= max);
}
export function matchesApplicant(
  c: Candidate,
  f: Filters,
  placements: Placement[],
  matchesAge = ageFilterFor(f),
) {
  const term = f.term.trim().toLowerCase();
  return (
    (!f.centre || f.centre === sourceKey(c)) &&
    (!term ||
      [
        c.display_name,
        c.first_name,
        c.last_name,
        c.external_reference_id,
        c.identity_mode === "guest" ? c.submission_id : null,
        c.sevadar_id,
      ].some((v) => v?.toLowerCase().includes(term))) &&
    (!f.availability || f.availability === c.availability) &&
    matchesAge(applicantAge(c)) &&
    matchesAttendance(c, f) &&
    matchesSeva(f.current, c) &&
    (!f.previous ||
      lastTourAreas(c).some(
        ({ value }) =>
          value === f.previous ||
          (value === "unmatched" && f.previous === "unavailable"),
      )) &&
    (!f.placement ||
      (f.placement === "assigned" ? placements.length > 0 : !placements.length))
  );
}
function SevaOptions({
  areas,
  missingArea = false,
}: {
  areas: string[];
  missingArea?: boolean;
}) {
  return (
    <>
      <option value="">All</option>
      {areas.map((area) => (
        <option key={area} value={"area:" + area}>
          {area}
        </option>
      ))}
      <option value="none">None recorded</option>
      {missingArea && <option value="missing-area">{missingAreaLabel}</option>}
      <option value="unavailable">Unavailable</option>
      <option value="unmatched">No local SIMS match</option>
    </>
  );
}
export function ReviewFilters({
  attendanceWindow,
  onAttendanceWindow,
  filters,
  options,
  update,
  clear,
  allocationsView,
}: {
  attendanceWindow?: AllocationAttendanceWindow;
  onAttendanceWindow?: (next: AllocationAttendanceWindow) => void;
  filters: Filters;
  options: ReturnType<typeof reviewOptions>;
  update: (key: keyof Filters, value: string) => void;
  clear: () => void;
  allocationsView: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const [draftDates, setDraftDates] = useState<{
    from: string;
    to: string;
  } | null>(null);
  const dates =
    draftDates ??
    (attendanceWindow?.period === "custom" ? attendanceWindow : null);
  const reversed = !!(dates?.from && dates.to && dates.from > dates.to);
  const filterId = useId();
  const detailFilters = filterSummaries(filters);
  const canClear = !!(
    filters.term ||
    filters.centre ||
    (!allocationsView &&
      (filters.availability ||
        filters.placement ||
        detailFilters.length ||
        dates ||
        (attendanceWindow && attendanceWindow.period !== "12m")))
  );
  return (
    <section className={styles.filters} aria-labelledby={filterId + "-title"}>
      <h2 className="sr-only" id={filterId + "-title"}>
        {allocationsView ? "Find allocations" : "Find people"}
      </h2>
      <div className={styles.quickFilters}>
        <Field label="Search people">
          <input
            type="search"
            placeholder="Name or ID"
            style={inputStyle}
            value={filters.term}
            onChange={(e) => update("term", e.target.value)}
          />
        </Field>
        <Field label="Source centre">
          <select
            style={inputStyle}
            value={filters.centre}
            onChange={(e) => update("centre", e.target.value)}
          >
            <option value="">All contributing centres</option>
            {options.centres.map((centre) => (
              <option key={centre.key} value={centre.key}>
                {centre.label} (
                {allocationsView
                  ? `${centre.placements} ${centre.placements === 1 ? "allocation" : "allocations"}`
                  : `${centre.eligible} eligible`}
                )
              </option>
            ))}
          </select>
        </Field>
        {!allocationsView && (
          <>
            <Field label="Availability">
              <select
                style={inputStyle}
                value={filters.availability}
                onChange={(e) => update("availability", e.target.value)}
              >
                <option value="">All responses</option>
                <option value="yes">All dates</option>
                <option value="partial">Partial availability</option>
              </select>
            </Field>
            <Field label="Allocation status">
              <select
                style={inputStyle}
                value={filters.placement}
                onChange={(e) => update("placement", e.target.value)}
              >
                <option value="">Any allocation</option>
                <option value="unassigned">Unassigned</option>
                <option value="assigned">Assigned</option>
              </select>
            </Field>
            {attendanceWindow && onAttendanceWindow && (
              <Field label="Attendance period">
                <select
                  style={inputStyle}
                  value={dates ? "custom" : attendanceWindow.period}
                  onChange={(e) => {
                    const period = e.target.value;
                    if (period === "custom")
                      setDraftDates({ from: "", to: "" });
                    else if (
                      period === "12m" ||
                      period === "6m" ||
                      period === "1m"
                    ) {
                      setDraftDates(null);
                      onAttendanceWindow({ period });
                    }
                  }}
                >
                  <option value="12m">Last 12 months</option>
                  <option value="6m">Last 6 months</option>
                  <option value="1m">Last month</option>
                  <option value="custom">Custom dates</option>
                </select>
              </Field>
            )}
          </>
        )}
        <div className={styles.filterActions}>
          {!allocationsView && (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              aria-expanded={expanded}
              aria-controls={filterId}
              onClick={() => setExpanded((v) => !v)}
            >
              <Icon name="filter" width={14} height={14} />
              {expanded ? "Fewer filters" : "More filters"}
              {detailFilters.length ? ` (${detailFilters.length})` : ""}
            </button>
          )}
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => {
              setDraftDates(null);
              clear();
            }}
            disabled={!canClear}
          >
            Clear filters
          </button>
        </div>
      </div>
      {!allocationsView && (
        <>
          {dates && onAttendanceWindow && (
            <form
              className={styles.attendanceDates}
              aria-label="Custom attendance dates"
              onSubmit={(e) => {
                e.preventDefault();
                if (
                  !dates.from ||
                  !dates.to ||
                  reversed ||
                  !e.currentTarget.checkValidity()
                )
                  return;
                onAttendanceWindow({
                  period: "custom",
                  from: dates.from,
                  to: dates.to,
                });
                setDraftDates(null);
              }}
            >
              <Field label="Attendance from">
                <input
                  type="date"
                  style={inputStyle}
                  required
                  max={dates.to || "9999-12-31"}
                  value={dates.from}
                  onChange={(e) =>
                    setDraftDates({ from: e.target.value, to: dates.to })
                  }
                />
              </Field>
              <Field label="Attendance to">
                <input
                  type="date"
                  style={inputStyle}
                  required
                  min={dates.from || undefined}
                  max="9999-12-31"
                  value={dates.to}
                  onChange={(e) =>
                    setDraftDates({ from: dates.from, to: e.target.value })
                  }
                />
              </Field>
              <button
                type="submit"
                className="btn btn-outline btn-sm"
                disabled={!dates.from || !dates.to || reversed || !draftDates}
              >
                Apply dates
              </button>
              <small aria-live="polite">
                {reversed
                  ? "End date must be on or after the start date."
                  : "Both dates are included."}
              </small>
            </form>
          )}
          {!expanded && detailFilters.length > 0 && (
            <div
              className={styles.actions}
              role="group"
              aria-label="Additional filters"
            >
              {detailFilters.map(({ key, label }) => (
                <button
                  key={key}
                  type="button"
                  className="btn btn-ghost btn-sm"
                  aria-label={`Remove filter: ${label}`}
                  onClick={() => update(key, "")}
                >
                  {label}
                  <span aria-hidden="true">×</span>
                </button>
              ))}
            </div>
          )}
          <div id={filterId} hidden={!expanded} className={styles.filterGrid}>
            <div className={styles.numericFilter}>
              <Field
                label={attendanceWindowLabel(
                  attendanceWindow ?? { period: "12m" },
                )}
              >
                <select
                  style={inputStyle}
                  value={filters.attendance}
                  onChange={(e) => update("attendance", e.target.value)}
                >
                  <option value="">Any attendance</option>
                  {ATTENDANCE_OP_OPTS.map(({ value, label }) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                  <option value="unavailable">Unavailable</option>
                </select>
              </Field>
              {filters.attendance && filters.attendance !== "unavailable" && (
                <div className={styles.countBounds}>
                  <FilterNumber
                    label="Attendance count"
                    max={rosterAttendanceMax}
                    value={filters.attendanceCount}
                    change={(value) => update("attendanceCount", value)}
                  />
                  {filters.attendance === "between" && (
                    <>
                      <span>to</span>
                      <FilterNumber
                        label="Attendance upper count"
                        max={rosterAttendanceMax}
                        value={filters.attendanceUpper}
                        change={(value) => update("attendanceUpper", value)}
                      />
                    </>
                  )}
                  <span>days</span>
                </div>
              )}
            </div>
            <div className={styles.numericFilter}>
              <Field label="Age (approx.)">
                <select
                  style={inputStyle}
                  value={filters.ageBand}
                  title="Approximate age this year, based on the SIMS birth year"
                  onChange={(e) => update("ageBand", e.target.value)}
                >
                  <option value="">Any age</option>
                  {AGE_BAND_OPTS.map(({ value, label }) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                  <option value="unknown">Age unknown</option>
                </select>
              </Field>
              {filters.ageBand === "custom" && (
                <div className={styles.countBounds}>
                  <FilterNumber
                    label="Minimum age"
                    placeholder="Min"
                    max={AGE_MAX}
                    value={filters.ageMin}
                    change={(v) => update("ageMin", v)}
                  />
                  <span>to</span>
                  <FilterNumber
                    label="Maximum age"
                    placeholder="Max"
                    max={AGE_MAX}
                    value={filters.ageMax}
                    change={(v) => update("ageMax", v)}
                  />
                  <span>years</span>
                </div>
              )}
            </div>
            <Field label="Current seva">
              <select
                style={inputStyle}
                value={filters.current}
                onChange={(e) => update("current", e.target.value)}
              >
                <SevaOptions areas={options.current} />
              </select>
            </Field>
            <Field label={lastTourSevaLabel}>
              <select
                style={inputStyle}
                value={filters.previous}
                onChange={(e) => update("previous", e.target.value)}
              >
                <SevaOptions
                  areas={options.previous}
                  missingArea={options.missingPreviousArea}
                />
              </select>
            </Field>
          </div>
        </>
      )}
    </section>
  );
}
function filterSummaries(f: Filters) {
  const items: { key: keyof Filters; label: string }[] = [];
  const range = (min?: number, max?: number) =>
    min !== undefined && max !== undefined
      ? min === max
        ? String(min)
        : `${min}–${max}`
      : min !== undefined
        ? `${min}+`
        : max !== undefined
          ? `≤${max}`
          : "";
  if (f.attendance) {
    const b = rosterAttendanceBounds(f);
    const bounds = b && range(b.min, b.max);
    const value =
      f.attendance === "unavailable"
        ? "Unavailable"
        : f.attendance !== "between" && f.attendanceCount !== ""
          ? `${ATTENDANCE_OP_OPTS.find((o) => o.value === f.attendance)?.label} ${f.attendanceCount} ${attendanceUnit("all", Number(f.attendanceCount))}`
          : bounds
            ? `${bounds} days`
            : "Recorded counts only";
    items.push({ key: "attendance", label: `Attendance: ${value}` });
  }
  if (f.ageBand) {
    const b = ageParams(f.ageBand, f.ageMin, f.ageMax);
    const value =
      f.ageBand === "custom"
        ? range(b.ageMin, b.ageMax) || "Known ages only"
        : (AGE_BAND_OPTS.find((o) => o.value === f.ageBand)?.label ??
          "Unknown");
    items.push({ key: "ageBand", label: `Age: ${value}` });
  }
  for (const [key, prefix] of [
    ["current", "Current seva"],
    ["previous", lastTourSevaLabel],
  ] as const) {
    if (f[key]) {
      const value =
        f[key] === "none"
          ? "None recorded"
          : f[key] === "unmatched"
            ? "No local SIMS match"
            : f[key] === "unavailable"
              ? "Unavailable"
              : f[key] === "missing-area"
                ? missingAreaLabel
                : f[key].replace(/^area:/, "");
      items.push({
        key,
        label: `${prefix}: ${value}`,
      });
    }
  }
  return items;
}
function FilterNumber({
  label,
  max,
  placeholder,
  value,
  change,
}: {
  label: string;
  max: number;
  placeholder?: string;
  value: string;
  change: (value: string) => void;
}) {
  return (
    <input
      type="number"
      inputMode="numeric"
      min={0}
      max={max}
      placeholder={placeholder}
      step={1}
      style={{ ...inputStyle, paddingInline: "0.35rem" }}
      aria-label={label}
      value={value}
      onChange={(e) => {
        const next = e.target.value;
        if (/^\d*$/.test(next) && Number(next) <= max) change(next);
      }}
    />
  );
}
export function ReviewRow({
  host,
  attendanceLabel,
  candidate: c,
  placements,
  checked,
  disabled,
  selectionAtLimit,
  onCheck,
  onAssign,
  onFindMatch,
  onRemove,
  removalPending,
  expanded,
  profileHref,
}: {
  host: TourHost;
  attendanceLabel: string;
  candidate: Candidate;
  placements: Placement[];
  checked: boolean;
  disabled: boolean;
  selectionAtLimit: boolean;
  onCheck: (checked: boolean) => void;
  onAssign: (button: HTMLButtonElement) => void;
  onFindMatch?: (button: HTMLButtonElement) => void;
  onRemove?: (placement: Placement) => void;
  removalPending: boolean;
  expanded: boolean;
  profileHref?: string;
}) {
  const days = recordedDays(c);
  const current = currentSeva(c);
  const age = applicantAge(c);
  return (
    <tr className={styles.reviewRow} data-selected={checked}>
      <td className={styles.checkCell}>
        <input
          aria-label={`Select ${c.display_name}`}
          type="checkbox"
          checked={checked}
          disabled={disabled || (!checked && selectionAtLimit)}
          onChange={(e) => onCheck(e.target.checked)}
        />
      </td>
      <td className={styles.personCell}>
        <div className={styles.person}>
          <ApplicantAvatar person={c} />
          <div>
            {profileHref ? (
              <Link
                prefetch={false}
                href={profileHref}
                className={styles.nameLink}
              >
                {c.display_name}
              </Link>
            ) : (
              <strong>{c.display_name}</strong>
            )}
            <small className={styles.personMeta}>
              <span>
                {age === null ? "Age unknown" : `Age (approx.): ${age}`}
              </span>
              <span aria-hidden="true"> · </span>
              <span>{sourceDisplayName(c)}</span>
              {c.identity_mode === "guest" && (
                <>
                  <span aria-hidden="true"> · </span>
                  <span>Guest EOI</span>
                </>
              )}
            </small>
            {c.phone_number && (
              <small className={styles.personMeta}>
                <span className="sr-only">Phone: </span>
                {c.phone_number}
              </small>
            )}
            {c.identity_mode === "guest" && (
              <details className={styles.guestId}>
                <summary>Guest submission ID</summary>
                <code>{c.submission_id}</code>
              </details>
            )}
          </div>
        </div>
        {!c.sevadar_id && (
          <small>
            No local SIMS match · attendance and seva history unavailable
          </small>
        )}
        {onFindMatch && (
          <button
            type="button"
            className="btn btn-outline btn-sm"
            aria-haspopup="dialog"
            aria-label={`Find match for ${c.display_name}`}
            onClick={(e) => onFindMatch(e.currentTarget)}
          >
            Find match
          </button>
        )}
      </td>
      <td className={styles.attendanceCell}>
        <span className={styles.mobileLabel}>{attendanceLabel}</span>
        {days === null ? (
          <span className="faint">Unavailable</span>
        ) : (
          <span>
            <b className="tnum">{days}</b> {attendanceUnit("all", days)}
          </span>
        )}
      </td>
      <td className={styles.availabilityCell}>
        <span className={styles.mobileLabel}>Availability</span>
        <Badge kind={c.availability === "yes" ? "ok" : "warn"}>
          {c.availability === "yes" ? "All dates" : "Partial"}
        </Badge>
        {!!c.unavailable_dates?.length && (
          <small>Unavailable: {c.unavailable_dates.join(", ")}</small>
        )}
      </td>
      <td className={styles.historyCell}>
        <span className={styles.mobileLabel}>Current seva</span>
        {current !== null
          ? current.length
            ? [...new Set(current.map(currentSevaLabel))].map((label) => (
                <div className={styles.sevaItem} key={label}>
                  {label}
                </div>
              ))
            : "None recorded"
          : "Unavailable"}
      </td>
      <td className={styles.lastCell}>
        <span className={styles.mobileLabel}>{lastTourSevaLabel}</span>
        {lastTourAreas(c).map(({ value, label, year }) => (
          <div
            key={year === undefined ? value : `${year}:${value}`}
            className={styles.sevaItem}
          >
            {year === undefined ? label : `${label} (${year})`}
          </div>
        ))}
      </td>
      <td className={styles.placementCell}>
        <span className={styles.mobileLabel}>Tour allocation</span>
        {placements.length ? (
          placements.map((a) => (
            <div className={styles.savedPlacement} key={a.id}>
              <span>
                {a.target_label}{" "}
                <small>Role: {tourRoleLabel(host, a.role)}</small>
              </span>
              {onRemove && (
                <button
                  type="button"
                  className={styles.removePlacement}
                  aria-label={`Remove ${a.target_label} from ${a.display_name}`}
                  aria-haspopup="dialog"
                  disabled={removalPending}
                  onClick={() => onRemove(a)}
                >
                  Remove
                </button>
              )}
            </div>
          ))
        ) : (
          <small>Unassigned</small>
        )}
        <button
          type="button"
          className={styles.assignButton}
          aria-label={
            expanded
              ? `Close assignment for ${c.display_name}`
              : `Assign seva to ${c.display_name}`
          }
          aria-expanded={expanded}
          disabled={disabled}
          onClick={(e) => onAssign(e.currentTarget)}
        >
          {expanded ? "Close" : "Assign area"}{" "}
          <Icon
            name="chevDown"
            style={{
              width: 14,
              height: 14,
              transform: expanded ? "rotate(180deg)" : undefined,
            }}
          />
        </button>
      </td>
    </tr>
  );
}
