/**
 * Tour EOI page helpers — labels, filter options, attendance bounds and
 * answer/datetime formatting for the tour EOI mirror. Pure (no React), so the
 * rules the page relies on are unit tested on their own.
 */
import type { BadgeKind } from "@/components/primitives";
import { formatDisplayDate, formatDisplayDateTime } from "@/lib/utils";
import type {
  CurrentUser,
  TourEoiAreaCoverage,
  TourEoiExistingSeva,
  TourEoiLastTourSeva,
  TourEoiQuestion,
  TourEoiRowSubmission,
  TourEoiRun,
  TourEoiSevadarCounts,
  TourEoiSevadarRow,
  TourEoiStatus,
} from "@/lib/api-types";
import type {
  TourEoiAgeBand,
  TourEoiAttendanceDay,
  TourEoiAttendancePeriod,
  TourEoiEoiFilter,
  TourEoiSort,
} from "@/lib/tour-eoi-api";

/** Configuring the national feed is separate from reading submissions or running a sync. */
export function mayManageTourEoiFeed(
  user?: Pick<CurrentUser, "roles" | "is_national"> | null,
) {
  return !!(user?.is_national && user.roles.includes("NATIONAL_ADMIN"));
}

export interface TourEoiOption {
  value: string;
  label: string;
}

export const EOI_PEOPLE_PAGE_SIZE = 100;

/** Highest attendance count the backend accepts as a bound. */
export const ATTENDANCE_MAX = 1000;
/** EOI centre fallbacks until the API names the centre. */
export const DEFAULT_CENTRE_NAME = "Melbourne";

export const MATCH_META: Record<
  string,
  { label: string; kind: BadgeKind; hint: string }
> = {
  MATCHED: {
    label: "Matched",
    kind: "ok",
    hint: "ID and initials match a SIMS sevadar",
  },
  CHECK_INITIALS: {
    label: "Check initials",
    kind: "warn",
    hint: "ID found in SIMS, but the initials on the form differ",
  },
  NOT_FOUND: {
    label: "Not in SIMS",
    kind: "gray",
    hint: "No SIMS sevadar has this ID",
  },
  AMBIGUOUS: {
    label: "Ambiguous",
    kind: "warn",
    hint: "The identifiers conflict or do not identify one SIMS sevadar. Review before allocating.",
  },
  INVALID_REFERENCE: {
    label: "Invalid ID",
    kind: "danger",
    hint: "The ID entered on the form is not a valid SIMS ID",
  },
};

export function matchMeta(status: string): {
  label: string;
  kind: BadgeKind;
  hint: string;
} {
  return MATCH_META[status] ?? { label: status, kind: "gray", hint: "" };
}

export const MATCH_OPTS: TourEoiOption[] = Object.entries(MATCH_META).map(
  ([value, m]) => ({ value, label: m.label }),
);
export const AVAILABILITY_OPTS: TourEoiOption[] = [
  { value: "yes", label: "All dates" },
  { value: "partial", label: "Some dates" },
  { value: "no", label: "Not available" },
  { value: "unknown", label: "Not recorded" },
];
// Counted on the EOI centre's calendar day.
export const ATTENDANCE_DAY_OPTS: TourEoiOption[] = [
  { value: "saturday", label: "Saturdays" },
  { value: "sunday", label: "Sundays" },
];

export type AttendanceOp = "" | "gt" | "gte" | "lt" | "lte" | "eq" | "between";
export const ATTENDANCE_OP_OPTS: { value: AttendanceOp; label: string }[] = [
  { value: "gt", label: "More than" },
  { value: "gte", label: "At least" },
  { value: "lt", label: "Less than" },
  { value: "lte", label: "At most" },
  { value: "eq", label: "Exactly" },
  { value: "between", label: "Between" },
];
// SIMS records only male/female; the backend accepts M or F.
export const GENDER_OPTS: TourEoiOption[] = [
  { value: "F", label: "Female" },
  { value: "M", label: "Male" },
];
// From the recorded birth year. Bands don't overlap: each starts the year after
// the previous one ends (40 is in 18–40, 41 in 41–50), so a person is in one band.
export const AGE_BAND_OPTS: (TourEoiOption & { min?: number; max?: number })[] =
  [
    { value: "under_18", label: "Under 18", max: 17 },
    { value: "18_40", label: "18–40", min: 18, max: 40 },
    { value: "40_50", label: "41–50", min: 41, max: 50 },
    { value: "50_60", label: "51–60", min: 51, max: 60 },
    { value: "60_70", label: "61–70", min: 61, max: 70 },
    { value: "over_70", label: "Over 70", min: 71 },
    { value: "custom", label: "Custom" },
  ];
/** Highest age the backend accepts as a custom bound. */
export const AGE_MAX = 120;

// The default (last 12 months) is the select's "all" entry.
export const ATTENDANCE_PERIOD_OPTS: TourEoiOption[] = [
  { value: "6m", label: "Last 6 months" },
  { value: "1m", label: "Last 1 month" },
  { value: "custom", label: "Custom" },
];
export const ATTENDANCE_PERIOD_LABEL: Record<TourEoiAttendancePeriod, string> =
  {
    "12m": "12m",
    "6m": "6m",
    "1m": "1m",
    custom: "custom",
  };
export const SEVA_CATEGORY_OPTS: TourEoiOption[] = [
  { value: "Satsang", label: "Satsang" },
  { value: "Property", label: "Property" },
];
export const SORT_OPTS: { value: TourEoiSort; label: string }[] = [
  { value: "name", label: "Name" },
  { value: "attendance", label: "Attendance (most first)" },
  { value: "submitted", label: "EOI date (newest first)" },
];
export const EOI_SEGMENTS: { value: TourEoiEoiFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "submitted", label: "Submitted" },
  { value: "not_submitted", label: "Not submitted" },
];

/** Non-active SIMS v2 sevadar statuses, as read in "Sevadar is … in SIMS". */
const SEVADAR_STATUS_LABEL: Record<string, string> = {
  Cancelled: "cancelled",
  "On Break": "on break",
  Pipeline: "in the pipeline",
  Closed: "closed",
  Blocked: "blocked",
};

export const ATTENDANCE_DAY_UNIT: Record<
  TourEoiAttendanceDay,
  [string, string]
> = {
  all: ["day", "days"],
  saturday: ["Saturday", "Saturdays"],
  sunday: ["Sunday", "Sundays"],
};

/** Singular/plural unit for an attendance count on the chosen day filter. */
export function attendanceUnit(
  day: string | null | undefined,
  count?: number,
): string {
  const [one, many] =
    ATTENDANCE_DAY_UNIT[(day || "all") as TourEoiAttendanceDay] ??
    ATTENDANCE_DAY_UNIT.all;
  return count === 1 ? one : many;
}

export function parseUtc(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  // API datetimes are UTC with a trailing Z; read an offset-less value as UTC too.
  const d = new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(iso) ? iso : iso + "Z");
  return Number.isNaN(d.getTime()) ? null : d;
}

/** Date and time in the database centre zone, in the shared written-month format. */
export function formatCentreDateTime(iso: string | null | undefined): string {
  const d = parseUtc(iso);
  return d ? (formatDisplayDateTime(d.toISOString()) ?? "—") : "—";
}

/** Calendar date in the database centre zone. */
export function formatCentreDate(iso: string | null | undefined): string {
  const d = parseUtc(iso);
  return d ? (formatDisplayDate(d.toISOString()) ?? "—") : "—";
}

/** tour-eoi stamps updated_at a few microseconds after submitted_at on every new
 *  EOI, so only a gap of over a minute means the person came back and edited it. */
export function wasEdited(
  sub: Pick<TourEoiRowSubmission, "remote_submitted_at" | "remote_updated_at">,
): boolean {
  const submitted = parseUtc(sub.remote_submitted_at);
  const updated = parseUtc(sub.remote_updated_at);
  return (
    !!submitted && !!updated && updated.getTime() - submitted.getTime() > 60_000
  );
}

export function syncBadge(s: TourEoiStatus): {
  label: string;
  kind: BadgeKind;
} {
  if (!s.configured) return { label: "Not configured", kind: "gray" };
  if (!s.last_run) return { label: "Never synced", kind: "gray" };
  if (s.last_run.status === "FAILED")
    return { label: "Failed", kind: "danger" };
  if (s.stale) return { label: "Out of date", kind: "warn" };
  return { label: "Up to date", kind: "ok" };
}

export function autoSyncLabel(s: TourEoiStatus): string {
  if (!s.enabled || !s.configured) return "Auto-sync off";
  const mins = s.interval_minutes;
  if (mins % 60 !== 0) return `Auto-sync every ${mins} minutes`;
  const hours = mins / 60;
  return hours === 1
    ? "Auto-sync every hour"
    : `Auto-sync every ${hours} hours`;
}

export function runTriggerLabel(run: Pick<TourEoiRun, "trigger">): string {
  return run.trigger === "MANUAL" ? "manual" : "scheduled";
}

/** Hover summary of the last successful run; undefined for a failed one. */
export function runSummary(run: TourEoiRun | null | undefined) {
  if (!run || run.status !== "SUCCEEDED") return undefined;
  return (
    `Last run (${runTriggerLabel(run)}): ${run.fetched} fetched · ` +
    `${run.created} new · ${run.updated} updated · ${run.removed} removed`
  );
}

function toCount(raw: string, max: number): number | undefined {
  if (raw === "") return undefined;
  const n = Number(raw);
  return Number.isFinite(n)
    ? Math.min(Math.max(Math.trunc(n), 0), max)
    : undefined;
}

/** Inclusive [min, max] bounds for an attendance comparison; null = matches nobody. */
export function attendanceBounds(
  op: AttendanceOp,
  a: string,
  b: string,
  max = ATTENDANCE_MAX,
): { min?: number; max?: number } | null {
  const x = toCount(a, max);
  const y = toCount(b, max);
  if (!op) return {};
  if (op === "between") {
    // Either box alone still filters: "between [ ] and 5" means 0 to 5.
    if (x === undefined && y === undefined) return {};
    if (y === undefined) return { min: x };
    const low = x ?? 0;
    return { min: Math.min(low, y), max: Math.max(low, y) };
  }
  if (x === undefined) return {};
  switch (op) {
    case "gt":
      return x === max ? null : { min: x + 1 };
    case "gte":
      return { min: x };
    case "lt":
      return x === 0 ? null : { max: x - 1 };
    case "lte":
      return { max: x };
    case "eq":
      return { min: x, max: x };
  }
}

/** API bounds for {@link attendanceBounds}: a comparison that can match nobody
 *  ("less than 0") is sent as an empty range. */
export function attendanceParams(
  bounds: { min?: number; max?: number } | null,
): { attendanceMin?: number; attendanceMax?: number } {
  if (bounds === null) return { attendanceMin: 1, attendanceMax: 0 };
  return { attendanceMin: bounds.min, attendanceMax: bounds.max };
}

/** An operator with no number typed yet filters nothing. */
export function attendanceApplied(
  bounds: { min?: number; max?: number } | null,
): boolean {
  return (
    bounds === null || bounds.min !== undefined || bounds.max !== undefined
  );
}

/** Choices for one question's answer filter (the empty "Any answer" is implicit). */
export function answerFilterOptions(q: TourEoiQuestion): TourEoiOption[] {
  const presence = [
    { value: "answered", label: "Answered" },
    { value: "unanswered", label: "No answer" },
  ];
  if (q.question_type === "yes_no") {
    return [
      { value: "yes", label: "Yes" },
      { value: "no", label: "No" },
      { value: "unanswered", label: "No answer" },
    ];
  }
  if (q.options.length > 0) {
    return [
      ...q.options.map((o) => ({ value: `option:${o}`, label: o })),
      ...presence,
    ];
  }
  return presence;
}

/** `answer=` params: `<question id>:<token>` for every chosen filter, sorted so
 *  the query key does not depend on the order filters were picked in. */
export function answerParams(filters: Record<string, string>): string[] {
  return Object.entries(filters)
    .filter(([, token]) => token)
    .map(([qid, token]) => `${qid}:${token}`)
    .sort();
}

/** Display text for an answer value; null when the question was not answered. */
export function formatAnswerValue(value: unknown): string | null {
  if (value === undefined || value === null) return null;
  if (value === true) return "Yes";
  if (value === false) return "No";
  if (Array.isArray(value)) return value.map(String).join(", ");
  return String(value);
}

export interface AnswerEntry {
  id: string;
  prompt: string;
  /** undefined when the question was not answered. */
  value: unknown;
}

/** Active questions in form order (unanswered ones included), then any answers
 *  to retired or unknown questions. */
export function answerEntries(
  answers: { question_id: string; value: unknown }[],
  questions: TourEoiQuestion[],
): AnswerEntry[] {
  const byId = new Map(answers.map((a) => [a.question_id, a.value]));
  const known = new Set(questions.map((q) => q.id));
  return [
    ...questions
      .filter((q) => q.active || byId.has(q.id))
      .map((q) => ({ id: q.id, prompt: q.prompt, value: byId.get(q.id) })),
    ...answers
      .filter((a) => !known.has(a.question_id))
      .map((a) => ({
        id: a.question_id,
        prompt: "Removed question",
        value: a.value,
      })),
  ];
}

export function sevaLabel(seva: TourEoiExistingSeva): string {
  return (
    [seva.category, seva.sub_area ?? seva.area].filter(Boolean).join(" · ") ||
    "Seva"
  );
}

export function sevaPath(
  seva: Pick<TourEoiExistingSeva, "category" | "area" | "sub_area">,
): string {
  return [seva.category, seva.area, seva.sub_area].filter(Boolean).join(" → ");
}

/** Pieces of the "Last tour seva" cell; `role` is null for a plain sevadar. */
export function lastTourSevaView(seva: TourEoiLastTourSeva): {
  area: string;
  sub: string | null;
  when: string;
  title: string;
} {
  return {
    area: seva.area ?? seva.category ?? "Seva",
    sub: seva.sub_area && seva.sub_area !== seva.area ? seva.sub_area : null,
    when: seva.year ? `${seva.year} tour` : seva.event,
    title: [seva.event, seva.category, seva.area, seva.sub_area]
      .filter(Boolean)
      .join(" → "),
  };
}

/** "(34, F)" after the name: age from birth year and gender, when known. */
export function ageGenderLabel(
  row: Pick<TourEoiSevadarRow, "age" | "gender">,
): string | null {
  const parts = [row.age, row.gender].filter((v) => v != null && v !== "");
  return parts.length ? `(${parts.join(", ")})` : null;
}

export function legacyIdLabel(row: TourEoiSevadarRow): string {
  if (row.legacy_sevadar_id != null) return `ID ${row.legacy_sevadar_id}`;
  if (row.submission) return `ID ${row.submission.external_reference_id}`;
  return "No legacy ID";
}

/** Why a row is not an eligible (active) sevadar of the EOI centre. */
export function ineligibleNote(
  row: Pick<TourEoiSevadarRow, "sevadar_status" | "display_name">,
  centreName: string,
): string {
  const status = row.sevadar_status
    ? SEVADAR_STATUS_LABEL[row.sevadar_status]
    : undefined;
  if (status) return `Sevadar is ${status} in SIMS`;
  if (row.display_name) return `Not an active ${centreName} sevadar`;
  return "Not linked to a SIMS sevadar you can see";
}

export function segmentCount(
  counts: TourEoiSevadarCounts,
  segment: TourEoiEoiFilter,
): number {
  if (segment === "submitted") return counts.submitted;
  if (segment === "not_submitted") return counts.not_submitted;
  return counts.all;
}

export function coveragePercent(row: TourEoiAreaCoverage): number {
  return row.total === 0 ? 0 : Math.round((row.submitted / row.total) * 100);
}

function toAge(raw: string): number | undefined {
  if (raw === "") return undefined;
  const n = Number(raw);
  return Number.isFinite(n)
    ? Math.min(Math.max(Math.trunc(n), 0), AGE_MAX)
    : undefined;
}

/** API params for the age filter. A custom range with neither box filled filters
 *  nothing yet; a reversed pair is put in order, as an attendance "between" is. */
export function ageParams(
  band: string,
  minRaw: string,
  maxRaw: string,
): { ageBand?: TourEoiAgeBand; ageMin?: number; ageMax?: number } {
  if (!band) return {};
  if (band !== "custom") return { ageBand: band as TourEoiAgeBand };
  const a = toAge(minRaw);
  const b = toAge(maxRaw);
  if (a === undefined && b === undefined) return {};
  const low = a !== undefined && b !== undefined ? Math.min(a, b) : a;
  const high = a !== undefined && b !== undefined ? Math.max(a, b) : b;
  return {
    ageBand: "custom",
    ...(low !== undefined && { ageMin: low }),
    ...(high !== undefined && { ageMax: high }),
  };
}

/** Whether the age filter currently narrows the list. */
export function ageApplied(band: string, minRaw: string, maxRaw: string) {
  return !!ageParams(band, minRaw, maxRaw).ageBand;
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

/** API params for the attendance period. A custom period needs both dates, so it
 *  filters nothing (the default 12 months) until they are chosen; a reversed pair
 *  is put in order. ISO dates compare correctly as text. */
export function attendancePeriodParams(
  period: string,
  from: string,
  to: string,
): {
  attendancePeriod: TourEoiAttendancePeriod;
  attendanceFrom?: string;
  attendanceTo?: string;
} {
  if (period === "6m" || period === "1m") return { attendancePeriod: period };
  if (period !== "custom" || !ISO_DATE.test(from) || !ISO_DATE.test(to)) {
    return { attendancePeriod: "12m" };
  }
  return {
    attendancePeriod: "custom",
    attendanceFrom: from <= to ? from : to,
    attendanceTo: from <= to ? to : from,
  };
}

/** Column/filter wording for the attendance window the API actually counted. */
export function attendancePeriodText(
  period: string | null | undefined,
  from: string | null | undefined,
  to: string | null | undefined,
): string {
  if (period === "custom" && from && to) {
    return `${formatDisplayDate(from)} – ${formatDisplayDate(to)}`;
  }
  return (
    ATTENDANCE_PERIOD_LABEL[(period || "12m") as TourEoiAttendancePeriod] ??
    "12m"
  );
}
