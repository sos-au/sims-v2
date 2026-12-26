import Link from "next/link";
import { useId, useRef, useState, type ReactNode } from "react";
import useMediaQuery from "@mui/material/useMediaQuery";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import TextField from "@mui/material/TextField";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import { Icon } from "@/components/icon";
import { Badge, Field, inputStyle } from "@/components/primitives";
import { formatDisplayDate } from "@/lib/utils";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import type { AllocationAttendanceWindow } from "@/lib/tour-allocation-api";
import {
  AGE_BAND_OPTS,
  AGE_MAX,
  ATTENDANCE_OP_OPTS,
  GENDER_OPTS,
  ageParams,
  attendanceBounds,
  attendancePeriodText,
  attendanceUnit,
  type AttendanceOp,
} from "@/lib/tour-eoi";
import { ApplicantAvatar } from "./applicant-avatar";
import { ApplicantReviewTrigger } from "./applicant-review-sheet";
import reviewStyles from "./applicant-review-sheet.module.css";
import { tourRoleLabel, type TourHost } from "@/lib/tour-allocation";
import styles from "./workspace.module.css";
import filterStyles from "./roster-filter-bar.module.css";
import phoneStyles from "./roster-mobile-filters.module.css";
import { allocationSubAreaName, allocationSubAreaOptions } from "./area-path";
import { FilterSelect } from "./filter-select";
import { CurrentSevaPicker } from "./current-seva-picker";
import {
  currentSeva,
  currentSevaDisplay,
  currentSevaGroups,
  matchesCurrentSeva,
  matchesSevaType,
  missingAreaLabel,
} from "./roster-current-seva";
import { rosterAvailabilityLabel } from "./roster-availability";
import { nextSort, orderRows, type TableSort } from "./allocation-sort";

type Candidate = TourAllocationWorkspace["candidates"][number];
type Placement = TourAllocationWorkspace["assignments"][number];
export const initialFilters = {
  term: "",
  centre: "",
  availability: "",
  availableOn: "",
  gender: "",
  ageBand: "",
  ageMin: "",
  ageMax: "",
  attendance: "" as AttendanceOp | "unavailable",
  attendanceCount: "",
  attendanceUpper: "",
  current: "",
  sevaType: "",
  currentSubArea: "",
  previous: "",
  previousSubArea: "",
  placement: "",
  targetId: "",
};
export type Filters = typeof initialFilters;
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
function lastTourAreas(
  c: Candidate,
): { value: string; label: string; year?: number; subAreas?: string[] }[] {
  if (!c.sevadar_id) return [{ value: "unmatched", label: "Unavailable" }];
  const history = c.tour_seva_history;
  if (!history) return [{ value: "unavailable", label: "Unavailable" }];
  if (!history.length) return [{ value: "none", label: "None recorded" }];
  return history.map(({ area, year, sub_areas }) => ({
    value: area ? "area:" + area : "missing-area",
    label: area || missingAreaLabel,
    year,
    subAreas: sub_areas,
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
  const previousSubAreas = new Map<string, Set<string>>();
  for (const { value, subAreas } of previous) {
    if (!subAreas?.length) continue;
    const leaves = previousSubAreas.get(value) ?? new Set<string>();
    for (const leaf of subAreas) leaves.add(leaf);
    previousSubAreas.set(value, leaves);
  }
  return {
    areas: allocationSubAreaOptions(data.targets, data.assignments),
    centres: centreOptions(data),
    availabilityDates: data.availability_dates ?? [],
    current: currentSevaGroups(data.candidates),
    previousSubAreas,
    previous: unique(
      previous.flatMap(({ value, label }) =>
        value.startsWith("area:") ? [label] : [],
      ),
    ),
    missingPreviousArea: previous.some(({ value }) => value === "missing-area"),
  };
}
function recordedDays(c: Candidate) {
  return c.sevadar_id ? (c.attendance_12m ?? null) : null;
}

export const rosterSortLabels = {
  name: "Name",
  attendance: "Attendance",
  age: "Age",
  availability: "Availability",
  current: "Current seva",
  last: lastTourSevaLabel,
  allocation: "Tour allocation",
};
export type RosterSortKey = keyof typeof rosterSortLabels;
export type RosterSort = TableSort<RosterSortKey>;

const alphabetical = { asc: "A to Z", desc: "Z to A" };
export const directionWords = {
  name: alphabetical,
  attendance: { asc: "least first", desc: "most first" },
  age: { asc: "youngest first", desc: "oldest first" },
  availability: { asc: "all dates first", desc: "unavailable first" },
  current: alphabetical,
  last: alphabetical,
  allocation: alphabetical,
};

export const rosterSortValue = (sort: RosterSort) =>
  sort ? `${sort.key}:${sort.direction}` : "";

function firstDirection(key: RosterSortKey) {
  return key === "attendance" || key === "age" ? "desc" : "asc";
}

export const ROSTER_SORT_OPTIONS = [
  { value: "", label: "Default order", sort: null },
  ...(Object.keys(rosterSortLabels) as RosterSortKey[]).flatMap((key) => {
    const first = firstDirection(key);
    const directions = [first, first === "asc" ? "desc" : "asc"] as const;
    return directions.map((direction) => ({
      value: rosterSortValue({ key, direction }),
      label: `${rosterSortLabels[key]} (${directionWords[key][direction]})`,
      sort: { key, direction },
    }));
  }),
];

export function nextRosterSort(current: RosterSort, key: RosterSortKey) {
  return nextSort(current, key, firstDirection(key));
}

// For multi-area applicants use the first visible entry, not the full area path.
export function sortRoster<T extends Candidate>(
  people: readonly T[],
  sort: RosterSort,
  placements?: ReadonlyMap<string, Placement[]>,
): T[] {
  if (!sort) return [...people];
  return orderRows(people, sort.direction, (c) => {
    switch (sort.key) {
      case "name":
        return c.display_name;
      case "age":
        return applicantAge(c);
      case "attendance":
        return recordedDays(c);
      case "availability":
        return c.availability === "yes"
          ? 0
          : c.availability === "partial"
            ? 1
            : c.availability === "no"
              ? 2
              : null;
      case "current": {
        const first = currentSeva(c)?.[0];
        return first && currentSevaDisplay(first);
      }
      case "last":
        return c.sevadar_id ? c.tour_seva_history?.[0]?.area : null;
      case "allocation": {
        const first = placements?.get(c.submission_id)?.[0];
        return (
          first &&
          allocationSubAreaName(first.target_label, first.sub_area_name)
        );
      }
    }
  });
}
function applicantAge(c: Candidate) {
  return c.sevadar_id ? (c.age ?? null) : null;
}
export function matchesGender(filter: string, candidate?: Candidate) {
  const gender = candidate?.sevadar_id ? candidate.gender : null;
  return !filter || filter === (gender ?? "unknown");
}
export function matchesAvailability(
  { availability, availableOn }: Filters,
  candidate?: Candidate,
) {
  return (
    (!availability || availability === candidate?.availability) &&
    (!availableOn || candidate?.available_dates?.includes(availableOn) === true)
  );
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
    (!f.targetId || placements.some((p) => p.target_id === f.targetId)) &&
    (!term ||
      [
        c.display_name,
        c.first_name,
        c.last_name,
        c.external_reference_id,
        c.identity_mode === "guest" ? c.submission_id : null,
        c.sevadar_id,
      ].some((v) => v?.toLowerCase().includes(term))) &&
    matchesAvailability(f, c) &&
    matchesGender(f.gender, c) &&
    matchesAge(applicantAge(c)) &&
    matchesAttendance(c, f) &&
    matchesSevaType(f.sevaType, c) &&
    matchesCurrentSeva(c, f.current, f.currentSubArea) &&
    (!f.previous ||
      lastTourAreas(c).some(
        ({ value, subAreas }) =>
          (value === f.previous &&
            (!f.previousSubArea || subAreas?.includes(f.previousSubArea))) ||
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
  placementCounts,
  archived = false,
}: {
  attendanceWindow?: AllocationAttendanceWindow;
  onAttendanceWindow?: (next: AllocationAttendanceWindow) => void;
  filters: Filters;
  options: ReturnType<typeof reviewOptions>;
  update: (key: keyof Filters, value: string) => void;
  clear: () => void;
  allocationsView: boolean;
  placementCounts?: { all: number; assigned: number; unassigned: number };
  archived?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const [phoneOpen, setPhoneOpen] = useState(false);
  const phoneTrigger = useRef<HTMLButtonElement>(null);
  const smallScreen = useMediaQuery("(max-width: 40rem)");
  const phoneRoster = smallScreen && !allocationsView;
  const showDetails = phoneRoster ? phoneOpen : expanded;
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
  const previousSubAreas = options.previousSubAreas.get(filters.previous);
  if (!allocationsView && filters.targetId) {
    const label =
      options.areas.find(([id]) => id === filters.targetId)?.[1] ??
      "Selected sub-area";
    detailFilters.push({
      key: "targetId",
      label: "Allocated sub-area: " + label,
    });
  }
  const customWindow = attendanceWindow && attendanceWindow.period !== "12m";
  const selectedArea = options.current.find(
    (area) => area.value === filters.current,
  );
  const selectedLeaf = selectedArea?.options.find(
    (leaf) => leaf.value === filters.currentSubArea,
  )?.label;
  const currentLabel = selectedArea
    ? [selectedArea.parent, selectedLeaf].filter(Boolean).join(" / ")
    : {
        none: "None recorded",
        unavailable: "Unavailable",
        unmatched: "No local SIMS match",
      }[filters.current];
  const phoneSummary = [
    filters.centre &&
      (options.centres.find((centre) => centre.key === filters.centre)?.label ??
        filters.centre),
    filters.availability && rosterAvailabilityLabel(filters.availability),
    filters.availableOn &&
      `Available on: ${formatDisplayDate(filters.availableOn)}`,
    filters.placement === "assigned"
      ? "Assigned"
      : filters.placement === "unassigned"
        ? "Unassigned"
        : "",
    currentLabel && `Current seva: ${currentLabel}`,
    customWindow && attendanceWindowLabel(attendanceWindow),
    ...detailFilters.map((item) => item.label),
  ].filter(Boolean);
  const hiddenFilterCount =
    detailFilters.length + Number(Boolean(customWindow));
  const canClear = !!(
    filters.term ||
    filters.centre ||
    filters.targetId ||
    (!archived &&
      (filters.gender ||
        filters.sevaType ||
        filters.availability ||
        filters.availableOn)) ||
    (!allocationsView &&
      (filters.current ||
        filters.currentSubArea ||
        filters.placement ||
        detailFilters.length ||
        dates ||
        customWindow))
  );
  const allocatedSubAreaFilter = (
    <FilterSelect
      label={allocationsView ? "Sub-area" : "Allocated sub-area"}
      name="allocationSubArea"
      title="Filter by the sub-area allocated for this event"
      value={filters.targetId}
      onChange={(e) => update("targetId", e.target.value)}
    >
      <option value="">All sub-areas</option>
      {options.areas.map(([id, label]) => (
        <option key={id} value={id}>
          {label}
        </option>
      ))}
    </FilterSelect>
  );
  const sevaTypeFilter = (
    <FilterSelect
      label="Current seva type"
      title="Pool means no current seva recorded. People serving in both Property and Sunday match either category."
      value={filters.sevaType}
      onChange={(e) => update("sevaType", e.target.value)}
    >
      <option value="">All types</option>
      <option value="Property">Property sevadar</option>
      <option value="Sunday">Sunday sevadar</option>
      <option value="Pool">Pool</option>
    </FilterSelect>
  );
  const genderFilter = (
    <FilterSelect
      label="Gender"
      value={filters.gender}
      onChange={(e) => update("gender", e.target.value)}
    >
      <option value="">All genders</option>
      {GENDER_OPTS.map(({ value, label }) => (
        <option key={value} value={value}>
          {label}
        </option>
      ))}
      <option value="unknown">Unknown</option>
    </FilterSelect>
  );
  const availableOnFilter = !archived && (
    <FilterSelect
      label="Available on"
      title="Dates covered by the EOI forms for this event"
      value={filters.availableOn}
      disabled={!options.availabilityDates.length}
      onChange={(e) => update("availableOn", e.target.value)}
    >
      <option value="">
        {options.availabilityDates.length ? "Any date" : "No EOI dates"}
      </option>
      {options.availabilityDates.map((date) => (
        <option key={date} value={date}>
          {formatDisplayDate(date)}
        </option>
      ))}
    </FilterSelect>
  );
  const availabilityFilter = !archived && (
    <FilterSelect
      label="Availability"
      title="Availability reported on the EOI"
      value={filters.availability}
      onChange={(e) => update("availability", e.target.value)}
    >
      <option value="">All responses</option>
      <option value="yes">All dates</option>
      <option value="partial">Partial availability</option>
    </FilterSelect>
  );
  const quickFields = (
    <>
      {!allocationsView && availableOnFilter}
      {!allocationsView && availabilityFilter}
      <FilterSelect
        label="Source centre"
        name="sourceCentre"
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
      </FilterSelect>
      {allocationsView && !archived && genderFilter}
      {allocationsView && !archived && sevaTypeFilter}
      {allocationsView ? (
        allocatedSubAreaFilter
      ) : (
        <CurrentSevaPicker
          groups={options.current}
          value={filters.current}
          onChange={(value) => update("current", value)}
          subArea={filters.currentSubArea}
          onSubAreaChange={(value) => update("currentSubArea", value)}
        />
      )}
      {allocationsView && availabilityFilter}
      {allocationsView && availableOnFilter}
      <div className={styles.filterActions}>
        {!allocationsView && !phoneRoster && (
          <Button
            type="button"
            variant="outlined"
            size="small"
            startIcon={<Icon name="filter" width={14} height={14} />}
            aria-expanded={expanded}
            aria-controls={filterId}
            onClick={() => setExpanded((v) => !v)}
          >
            {expanded ? "Fewer filters" : "More filters"}
            {hiddenFilterCount ? ` (${hiddenFilterCount})` : ""}
          </Button>
        )}
        <Button
          type="button"
          variant="text"
          size="small"
          onClick={() => {
            setDraftDates(null);
            clear();
          }}
          disabled={!canClear}
        >
          Clear filters
        </Button>
      </div>
    </>
  );
  return (
    <section className={styles.filters} aria-labelledby={filterId + "-title"}>
      <h2 className="sr-only" id={filterId + "-title"}>
        {allocationsView ? "Find allocations" : "Find people"}
      </h2>
      {!allocationsView && (
        <div className={filterStyles.statusRow}>
          <ToggleButtonGroup
            className={filterStyles.statusGroup}
            aria-label="Allocation status"
            value={filters.placement}
            exclusive
            color="primary"
            size="small"
            onChange={(_, next: string | null) => {
              if (next !== null) update("placement", next);
            }}
          >
            {(
              [
                ["", "All applicants", placementCounts?.all],
                ["unassigned", "Unassigned", placementCounts?.unassigned],
                ["assigned", "Assigned", placementCounts?.assigned],
              ] as const
            ).map(([value, label, count]) => (
              <ToggleButton
                key={label}
                type="button"
                value={value}
                aria-label={label}
                aria-description={
                  count === undefined
                    ? undefined
                    : `${count.toLocaleString()} matching ${count === 1 ? "applicant" : "applicants"}`
                }
              >
                {label}
                {count !== undefined && (
                  <span className={filterStyles.count} aria-hidden="true">
                    {count.toLocaleString()}
                  </span>
                )}
              </ToggleButton>
            ))}
          </ToggleButtonGroup>
        </div>
      )}
      <div
        className={`${styles.quickFilters} ${allocationsView ? "" : phoneStyles.rosterQuick}`}
      >
        <TextField
          type="search"
          label="Search people"
          placeholder="Name or ID"
          size="small"
          fullWidth
          slotProps={{
            inputLabel: { shrink: true, style: { maxWidth: "120%" } },
          }}
          value={filters.term}
          onChange={(e) => update("term", e.target.value)}
        />
        {!allocationsView && (
          <Button
            className={phoneStyles.toggle}
            ref={phoneTrigger}
            type="button"
            variant="outlined"
            size="small"
            startIcon={<Icon name="filter" width={16} height={16} />}
            aria-expanded={phoneOpen}
            aria-controls={filterId + "-quick " + filterId}
            onClick={() => setPhoneOpen((open) => !open)}
          >
            Filters{phoneSummary.length ? ` (${phoneSummary.length})` : ""}
          </Button>
        )}
        {allocationsView ? (
          quickFields
        ) : (
          <div
            id={filterId + "-quick"}
            className={phoneStyles.quickFields}
            data-open={phoneOpen}
          >
            {quickFields}
          </div>
        )}
      </div>
      {phoneRoster && !phoneOpen && phoneSummary.length > 0 && (
        <p className={phoneStyles.summary}>{phoneSummary.join(" · ")}</p>
      )}
      {!allocationsView && (
        <>
          {!phoneRoster && !expanded && hiddenFilterCount > 0 && (
            <div
              className={styles.actions}
              role="group"
              aria-label="Additional filters"
            >
              {detailFilters.map(({ key, label }) => (
                <Chip
                  key={key}
                  component="button"
                  size="small"
                  variant="outlined"
                  label={label}
                  aria-label={`Remove filter: ${label}`}
                  onClick={() => update(key, "")}
                  onDelete={() => update(key, "")}
                />
              ))}
              {customWindow && onAttendanceWindow && (
                <Chip
                  component="button"
                  size="small"
                  variant="outlined"
                  label={attendanceWindowLabel(attendanceWindow)}
                  aria-label={`Remove filter: ${attendanceWindowLabel(attendanceWindow)}`}
                  onClick={() => {
                    setDraftDates(null);
                    onAttendanceWindow({ period: "12m" });
                  }}
                  onDelete={() => {
                    setDraftDates(null);
                    onAttendanceWindow({ period: "12m" });
                  }}
                />
              )}
            </div>
          )}
          <div
            id={filterId}
            hidden={!showDetails}
            className={styles.filterGrid}
          >
            {attendanceWindow && onAttendanceWindow && (
              <FilterSelect
                label="Attendance period"
                value={dates ? "custom" : attendanceWindow.period}
                onChange={(e) => {
                  const period = e.target.value;
                  if (period === "custom") setDraftDates({ from: "", to: "" });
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
              </FilterSelect>
            )}
            <div className={styles.numericFilter}>
              <FilterSelect
                label={attendanceWindowLabel(
                  attendanceWindow ?? { period: "12m" },
                )}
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
              </FilterSelect>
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
              <FilterSelect
                label="Age (approx.)"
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
              </FilterSelect>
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
            {genderFilter}
            {sevaTypeFilter}
            {allocatedSubAreaFilter}
            <FilterSelect
              label={lastTourSevaLabel}
              value={filters.previous}
              onChange={(e) => update("previous", e.target.value)}
            >
              <SevaOptions
                areas={options.previous}
                missingArea={options.missingPreviousArea}
              />
            </FilterSelect>
            <FilterSelect
              label="Last Tour sub-area"
              disabled={!previousSubAreas}
              value={filters.previousSubArea}
              onChange={(e) => update("previousSubArea", e.target.value)}
            >
              <option value="">
                {previousSubAreas
                  ? "All sub-areas"
                  : !filters.previous && options.previousSubAreas.size
                    ? "Choose area first"
                    : "None recorded"}
              </option>
              {[...(previousSubAreas ?? [])]
                .sort((a, b) => a.localeCompare(b))
                .map((leaf) => (
                  <option key={leaf} value={leaf}>
                    {leaf}
                  </option>
                ))}
            </FilterSelect>
          </div>
          {showDetails && dates && onAttendanceWindow && (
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
              <Button
                type="submit"
                variant="outlined"
                size="small"
                disabled={!dates.from || !dates.to || reversed || !draftDates}
              >
                Apply dates
              </Button>
              <small aria-live="polite">
                {reversed
                  ? "End date must be on or after the start date."
                  : "Both dates are included."}
              </small>
            </form>
          )}
          {phoneRoster && phoneOpen && (
            <Button
              type="button"
              variant="contained"
              className={phoneStyles.showResults}
              onClick={() => {
                setPhoneOpen(false);
                phoneTrigger.current?.focus();
              }}
            >
              Show results
            </Button>
          )}
        </>
      )}
    </section>
  );
}
function filterSummaries(f: Filters) {
  const items: { key: keyof Filters; label: string }[] = [];
  if (f.sevaType)
    items.push({
      key: "sevaType",
      label: f.sevaType === "Pool" ? "Pool" : f.sevaType + " sevadar",
    });
  if (f.gender) {
    const label =
      GENDER_OPTS.find(({ value }) => value === f.gender)?.label ?? "Unknown";
    items.push({ key: "gender", label: `Gender: ${label}` });
  }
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
  if (f.previous) {
    const value =
      f.previous === "none"
        ? "None recorded"
        : f.previous === "unmatched"
          ? "No local SIMS match"
          : f.previous === "unavailable"
            ? "Unavailable"
            : f.previous === "missing-area"
              ? missingAreaLabel
              : f.previous.replace(/^area:/, "");
    items.push({
      key: "previous",
      label: `${lastTourSevaLabel}: ${[value, f.previousSubArea].filter(Boolean).join(" / ")}`,
    });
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
  attendanceLabel,
  candidate: c,
  host,
  placements,
  allocationControls,
  checked,
  disabled,
  selectionAtLimit,
  onCheck,
  onFindMatch,
  profileHref,
}: {
  attendanceLabel: string;
  candidate: Candidate;
  host: TourHost;
  placements: Placement[];
  allocationControls: ReactNode;
  checked: boolean;
  disabled: boolean;
  selectionAtLimit: boolean;
  onCheck: (checked: boolean) => void;
  onFindMatch?: (button: HTMLButtonElement) => void;
  profileHref?: string;
}) {
  const [allocationOpen, setAllocationOpen] = useState(false);
  const allocationId = useId();
  const days = recordedDays(c);
  const current = currentSeva(c);
  const age = applicantAge(c);
  const currentLabels =
    current === null
      ? ["Unavailable"]
      : current.length
        ? [...new Set(current.map(currentSevaDisplay))]
        : ["None recorded"];
  const lastLabels = [
    ...new Set(
      lastTourAreas(c).map(({ label, year, subAreas }) => {
        const details = subAreas?.filter(
          (leaf) => leaf.toLowerCase() !== label.toLowerCase(),
        );
        const area = details?.length
          ? `${label} / ${details.join(", ")}`
          : label;
        return year === undefined ? area : `${area} (${year})`;
      }),
    ),
  ];
  return (
    <tr
      className={`${styles.reviewRow} ${reviewStyles.compactRow}`}
      data-selected={checked}
    >
      <td data-roster-column="selection" className={styles.checkCell}>
        <label className={reviewStyles.selectTarget}>
          <input
            aria-label={`Select ${c.display_name}`}
            type="checkbox"
            checked={checked}
            disabled={disabled || (!checked && selectionAtLimit)}
            onChange={(e) => onCheck(e.target.checked)}
          />
        </label>
      </td>
      <td data-roster-column="applicant" className={styles.personCell}>
        <div className={styles.person}>
          <ApplicantAvatar person={c} />
          <div>
            <div className={reviewStyles.nameRow}>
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
              <ApplicantReviewTrigger
                review={{
                  candidate: c,
                  centre: sourceDisplayName(c),
                  age,
                  attendance: { days, label: attendanceLabel },
                  current: currentLabels,
                  previous: lastLabels,
                  host,
                  placements,
                  profileHref,
                }}
              />
            </div>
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
              <small
                className={`${styles.personMeta} ${reviewStyles.secondary}`}
              >
                <span className="sr-only">Phone: </span>
                {c.phone_number}
              </small>
            )}
            {c.identity_mode === "guest" && (
              <details
                className={`${styles.guestId} ${reviewStyles.secondary}`}
              >
                <summary>Guest submission ID</summary>
                <code>{c.submission_id}</code>
              </details>
            )}
          </div>
        </div>
        {!c.sevadar_id && (
          <small className={reviewStyles.secondary}>
            No local SIMS match · attendance and seva history unavailable
          </small>
        )}
        {onFindMatch && (
          <button
            type="button"
            className={`btn btn-outline btn-sm ${reviewStyles.findMatch}`}
            aria-haspopup="dialog"
            aria-label={`Find match for ${c.display_name}`}
            onClick={(e) => onFindMatch(e.currentTarget)}
          >
            Find match
          </button>
        )}
      </td>
      <td
        data-roster-column="attendance"
        className={`${styles.attendanceCell} ${reviewStyles.secondary}`}
      >
        <span className={styles.mobileLabel}>{attendanceLabel}</span>
        {days === null ? (
          <span className="faint">Unavailable</span>
        ) : (
          <span>
            <b className="tnum">{days}</b> {attendanceUnit("all", days)}
          </span>
        )}
      </td>
      <td data-roster-column="age" className={styles.ageCell}>
        {age === null ? (
          <span className="faint">Unknown</span>
        ) : (
          <b className="tnum">{age}</b>
        )}
      </td>
      <td data-roster-column="availability" className={styles.availabilityCell}>
        <span className={`${styles.mobileLabel} ${reviewStyles.factLabel}`}>
          Availability
        </span>
        <Badge
          kind={
            c.availability === "yes"
              ? "ok"
              : c.availability === "partial"
                ? "warn"
                : "gray"
          }
        >
          {rosterAvailabilityLabel(c.availability)}
        </Badge>
        {!!c.unavailable_dates?.length && (
          <small className={reviewStyles.secondary}>
            Unavailable: {c.unavailable_dates.join(", ")}
          </small>
        )}
      </td>
      <td
        data-roster-column="current"
        className={`${styles.historyCell} ${reviewStyles.secondary}`}
      >
        <span className={styles.mobileLabel}>Current seva</span>
        {currentLabels.map((label) => (
          <div className={styles.sevaItem} key={label}>
            {label}
          </div>
        ))}
      </td>
      <td
        data-roster-column="last"
        className={`${styles.lastCell} ${reviewStyles.secondary}`}
      >
        <span className={styles.mobileLabel}>{lastTourSevaLabel}</span>
        {lastLabels.map((label) => (
          <div key={label} className={styles.sevaItem}>
            {label}
          </div>
        ))}
      </td>
      <td data-roster-column="allocation" className={styles.placementCell}>
        <div className={reviewStyles.compactAllocation}>
          <span className={reviewStyles.compactSummary}>
            <span className={`${styles.mobileLabel} ${reviewStyles.factLabel}`}>
              Tour allocation
            </span>
            <span data-roster-compact-summary="">
              {placements.length
                ? placements
                    .map(
                      (p) =>
                        `${allocationSubAreaName(p.target_label, p.sub_area_name)} (${tourRoleLabel(host, p.role)})`,
                    )
                    .join(" · ")
                : "Unassigned"}
            </span>
          </span>
          {allocationControls && placements.length > 0 && (
            <button
              type="button"
              data-roster-disclosure=""
              aria-label={`Edit allocation for ${c.display_name}`}
              aria-controls={allocationId}
              aria-expanded={allocationOpen}
              className={reviewStyles.disclosure}
              onClick={() => setAllocationOpen((open) => !open)}
            >
              Edit allocation{" "}
              <Icon name="chevDown" width={16} height={16} aria-hidden="true" />
            </button>
          )}
        </div>
        <div
          id={allocationId}
          data-roster-row-controls=""
          data-expanded={!placements.length || allocationOpen}
          data-unassigned={!placements.length}
        >
          {allocationControls}
        </div>
      </td>
    </tr>
  );
}
