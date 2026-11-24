import Link from "next/link";
import { useId, useState } from "react";
import { Icon } from "@/components/icon";
import {
  Avatar,
  Badge,
  Field,
  inputStyle,
  roleLabel,
} from "@/components/primitives";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import {
  ATTENDANCE_MAX,
  ATTENDANCE_OP_OPTS,
  attendanceApplied,
  attendanceBounds,
  attendanceUnit,
  sevaPath,
  type AttendanceOp,
} from "@/lib/tour-eoi";
import styles from "./workspace.module.css";

type Candidate = TourAllocationWorkspace["candidates"][number];
type Placement = TourAllocationWorkspace["assignments"][number];
export const initialFilters = {
  term: "",
  centre: "",
  availability: "",
  attendance: "" as AttendanceOp | "unavailable",
  attendanceCount: "",
  attendanceUpper: "",
  current: "",
  previous: "",
  placement: "",
};
export type Filters = typeof initialFilters;
type Seva = NonNullable<Candidate["existing_seva"]>[number];

function areaLabel(s: Seva) {
  return s.area || s.sub_area || s.category || "Seva";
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
function sourceLabel(slug: string) {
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
  return {
    centres: centreOptions(data),
    current: unique(
      data.candidates.flatMap((c) =>
        c.sevadar_id ? (c.existing_seva ?? []).map(areaLabel) : [],
      ),
    ),
    previous: unique(
      data.candidates.flatMap((c) =>
        c.sevadar_id && c.last_tour_seva ? [areaLabel(c.last_tour_seva)] : [],
      ),
    ),
  };
}
function matchesSeva(filter: string, linked: boolean, recorded: Seva[]) {
  if (!filter) return true;
  if (filter === "unmatched") return !linked;
  if (!linked) return false;
  return filter === "none"
    ? !recorded.length
    : recorded.some((s) => "area:" + areaLabel(s) === filter);
}
function recordedDays(c: Candidate) {
  return c.sevadar_id ? (c.attendance_12m ?? null) : null;
}
function matchesAttendance(c: Candidate, f: Filters) {
  if (!f.attendance) return true;
  const days = recordedDays(c);
  if (f.attendance === "unavailable") return days === null;
  const bounds = attendanceBounds(
    f.attendance,
    f.attendanceCount,
    f.attendanceUpper,
  );
  if (!attendanceApplied(bounds)) return true;
  return (
    days !== null &&
    bounds !== null &&
    (bounds.min === undefined || days >= bounds.min) &&
    (bounds.max === undefined || days <= bounds.max)
  );
}
export function matchesApplicant(
  c: Candidate,
  f: Filters,
  placements: Placement[],
) {
  const term = f.term.trim().toLowerCase();
  return (
    (!f.centre || f.centre === sourceKey(c)) &&
    (!term ||
      [c.display_name, c.external_reference_id, c.sevadar_id].some((v) =>
        v?.toLowerCase().includes(term),
      )) &&
    (!f.availability || f.availability === c.availability) &&
    matchesAttendance(c, f) &&
    matchesSeva(f.current, !!c.sevadar_id, c.existing_seva ?? []) &&
    matchesSeva(
      f.previous,
      !!c.sevadar_id,
      c.last_tour_seva ? [c.last_tour_seva] : [],
    ) &&
    (!f.placement ||
      (f.placement === "assigned" ? placements.length > 0 : !placements.length))
  );
}
function SevaOptions({ areas }: { areas: string[] }) {
  return (
    <>
      <option value="">All</option>
      {areas.map((area) => (
        <option key={area} value={"area:" + area}>
          {area}
        </option>
      ))}
      <option value="none">None recorded</option>
      <option value="unmatched">No local SIMS match</option>
    </>
  );
}
export function ReviewFilters({
  filters,
  options,
  update,
  clear,
  archived,
}: {
  filters: Filters;
  options: ReturnType<typeof reviewOptions>;
  update: (key: keyof Filters, value: string) => void;
  clear: () => void;
  archived: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const filterId = useId();
  const activeCount = Object.entries(filters).filter(
    ([key, value]) =>
      !["term", "attendanceCount", "attendanceUpper"].includes(key) && value,
  ).length;
  return (
    <div className={styles.filters}>
      <div className={styles.filterTitle}>
        <h2>Find people</h2>
        <div className={styles.actions}>
          <button
            type="button"
            className={`btn btn-ghost btn-sm ${styles.filterToggle}`}
            aria-controls={filterId}
            aria-expanded={expanded}
            onClick={() => setExpanded((v) => !v)}
          >
            <Icon name="filter" width={14} height={14} /> Filters
            {activeCount ? ` (${activeCount})` : ""}
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={clear}
            disabled={!Object.values(filters).some(Boolean)}
          >
            Clear filters
          </button>
        </div>
      </div>
      <div id={filterId} className={styles.filterGrid} data-expanded={expanded}>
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
                {archived
                  ? `${centre.placements} ${centre.placements === 1 ? "placement" : "placements"}`
                  : `${centre.eligible} eligible`}
                )
              </option>
            ))}
          </select>
        </Field>
        {!archived && (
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
            <div className={styles.attendanceFilter}>
              <Field label="Attendance (last 12 months)">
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
                  <AttendanceNumber
                    label="Attendance count"
                    value={filters.attendanceCount}
                    change={(value) => update("attendanceCount", value)}
                  />
                  {filters.attendance === "between" && (
                    <>
                      <span>to</span>
                      <AttendanceNumber
                        label="Attendance upper count"
                        value={filters.attendanceUpper}
                        change={(value) => update("attendanceUpper", value)}
                      />
                    </>
                  )}
                  <span>days</span>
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
            <Field label="Last Master Tour seva">
              <select
                style={inputStyle}
                value={filters.previous}
                onChange={(e) => update("previous", e.target.value)}
              >
                <SevaOptions areas={options.previous} />
              </select>
            </Field>
            <Field label="Placement status">
              <select
                style={inputStyle}
                value={filters.placement}
                onChange={(e) => update("placement", e.target.value)}
              >
                <option value="">Any placement</option>
                <option value="unassigned">Unassigned</option>
                <option value="assigned">Assigned</option>
              </select>
            </Field>
          </>
        )}
      </div>
    </div>
  );
}
function AttendanceNumber({
  label,
  value,
  change,
}: {
  label: string;
  value: string;
  change: (value: string) => void;
}) {
  return (
    <input
      type="number"
      inputMode="numeric"
      min={0}
      max={ATTENDANCE_MAX}
      step={1}
      style={{ ...inputStyle, paddingInline: "0.35rem" }}
      aria-label={label}
      value={value}
      onChange={(e) => {
        const next = e.target.value;
        if (/^\d*$/.test(next) && Number(next) <= ATTENDANCE_MAX) change(next);
      }}
    />
  );
}
function SevaSummary({ item }: { item: Seva }) {
  return (
    <>
      <span>{sevaPath(item) || "Seva"}</span>
      <small>{roleLabel(item.role)}</small>
    </>
  );
}
export function ReviewRow({
  candidate: c,
  placements,
  checked,
  disabled,
  onCheck,
  onAssign,
  onRemove,
  removalPending,
  expanded,
  profileHref,
}: {
  candidate: Candidate;
  placements: Placement[];
  checked: boolean;
  disabled: boolean;
  onCheck: (checked: boolean) => void;
  onAssign: () => void;
  onRemove?: (placement: Placement) => void;
  removalPending: boolean;
  expanded: boolean;
  profileHref?: string;
}) {
  const last = c.last_tour_seva;
  const days = recordedDays(c);
  const photo = c.photo_url;
  const thumbnail =
    c.sevadar_id &&
    photo &&
    /^\/api\/v1\/files\/[\w-]+\?variant=thumbnail$/.test(photo)
      ? photo
      : undefined;
  return (
    <tr className={styles.reviewRow} data-selected={checked}>
      <td className={styles.checkCell}>
        <input
          aria-label={`Select ${c.display_name}`}
          type="checkbox"
          checked={checked}
          disabled={disabled}
          onChange={(e) => onCheck(e.target.checked)}
        />
      </td>
      <td className={styles.personCell}>
        <div className={styles.person}>
          <Avatar size={32} name={c.display_name} src={thumbnail} />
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
              <span>{sourceDisplayName(c)}</span>
              <span aria-hidden="true"> · </span>
              <span>
                {c.identity_mode === "guest" ? "Guest EOI" : "Verified EOI"}
                {c.external_reference_id && ` · ${c.external_reference_id}`}
              </span>
            </small>
          </div>
        </div>
        {!c.sevadar_id && (
          <small>
            No local SIMS match · attendance and seva history unavailable
          </small>
        )}
      </td>
      <td className={styles.attendanceCell}>
        <span className={styles.mobileLabel}>Attendance (last 12 months)</span>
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
        {c.sevadar_id
          ? c.existing_seva?.length
            ? c.existing_seva.map((s, i) => (
                <div className={styles.sevaItem} key={i}>
                  <SevaSummary item={s} />
                </div>
              ))
            : "None recorded"
          : "Unavailable"}
      </td>
      <td className={styles.lastCell}>
        <span className={styles.mobileLabel}>Last Master Tour seva</span>
        {c.sevadar_id ? (
          last ? (
            <div className={styles.sevaItem}>
              <SevaSummary item={last} />
              <small>
                {[
                  last.event,
                  last.year && !last.event.includes(String(last.year))
                    ? last.year
                    : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </small>
            </div>
          ) : (
            "None recorded"
          )
        ) : (
          "Unavailable"
        )}
      </td>
      <td className={styles.placementCell}>
        <span className={styles.mobileLabel}>Tour placement</span>
        {placements.length ? (
          placements.map((a) => (
            <div className={styles.savedPlacement} key={a.id}>
              <span>{a.target_label}</span>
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
          onClick={onAssign}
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
