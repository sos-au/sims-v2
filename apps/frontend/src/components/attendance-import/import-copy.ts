// The only on-screen wording of the attendance import screens. Codes from the
// API (states, signals, warnings, skip reasons) never reach the screen.
import type {
  ActionResult,
  ImportBatch,
  ImportSummary,
  IntakeRecord,
  PeoplePage,
  PersonSummary,
} from "@/lib/attendance-intake-api";
import { formatDisplayDate, formatDisplayTime } from "@/lib/utils";
import type { components } from "../../../../../packages/api-contracts/openapi-types";

export type PersonGroup = PeoplePage["items"][number];
export type Candidate = PersonGroup["candidates"][number];
export type EarlierMatch = PersonGroup["earlier_matches"][number];
export type SkippedRow = NonNullable<ActionResult["skipped"]>[number];
export type SkipReason = SkippedRow["reason"];
export type UploadSummary = components["schemas"]["ImportUploadSummary"];
export type DeleteReasonCode =
  components["schemas"]["AttendanceDeleteCommand"]["reason_code"];

export const EMPTY_QUEUE_TEXT =
  "Nothing to review. All uploaded check-ins are matched, already in SIMS or deleted.";
export const NO_PEOPLE_IN_DATES_TEXT =
  "No one in this list has a check-in in these dates. Change or clear the dates to see other people.";
export const NO_ACCESS_TEXT =
  "You cannot open Attendance Import because your role does not include the attendance import queue. Ask a national administrator if you need it.";
export const NO_HOME_CENTRE_TEXT =
  "Attendance import is not available: this database's centre is not set. Ask the system administrator to set it.";
export const NO_SUGGESTIONS_TEXT =
  "No suggestions. Use “Find a sevadar” to search all sevadars by name or mobile.";
export const NOT_SUPPLIED = "Not supplied";
export const NO_CONTACT = "No mobile or email";
export const SEARCH_MORE_TEXT =
  "Showing the first 20. Type more of the name or the mobile to narrow the list.";
export const VIEW_PROFILE = "View profile";

export function profileLinkName(name: string): string {
  return `View ${name}'s profile (opens in a new tab)`;
}

// Many names are common; the reference tells two sevadars of one name apart.
export function sevadarRefText(
  reference: string | null | undefined,
  name: string,
): string {
  return reference ? `${reference} · ${name}` : name;
}

export function formatCount(value: number): string {
  return value.toLocaleString("en-AU");
}

function plural(value: number, one: string, many: string): string {
  return `${formatCount(value)} ${value === 1 ? one : many}`;
}

export function checkInsText(value: number): string {
  return plural(value, "check-in", "check-ins");
}

export function peopleText(value: number): string {
  return plural(value, "person", "people");
}

// --- summary (owner wording, 17 Nov) -------------------------------------------

/** One summary line: "{label}: {value}{rest}", with the value as the figure. */
export type SummaryPart = { label: string; value: string; rest: string };

export function summaryParts(
  summary: ImportSummary,
  contractorsShown: boolean,
) {
  return {
    checkIns: {
      label: "Check-ins",
      value: formatCount(summary.total_rows),
      rest: ` from ${plural(summary.batch_count, "file", "files")}`,
    },
    people: {
      label: "People",
      value: formatCount(summary.people),
      rest: " (by name and mobile as typed)",
    },
    matched: {
      label: "Matched",
      value: checkInsText(summary.matched_rows),
      rest: `, to ${plural(summary.matched_profiles, "SIMS profile", "SIMS profiles")}`,
    },
    review: {
      label: "To review",
      value: checkInsText(summary.review_rows),
      rest: ` (${peopleText(summary.review_people)})`,
    },
    already: {
      label: "Already in SIMS",
      value: checkInsText(summary.already_recorded_rows),
      rest: " (not added again)",
    },
    contractor: {
      label: "Likely contractor",
      value: checkInsText(summary.contractor_rows),
      rest: contractorsShown ? " (shown)" : " (hidden)",
    },
    deleted: {
      label: "Deleted",
      value: formatCount(summary.deleted_rows),
      rest: "",
    },
    invalid: {
      label: "Can't be read",
      value: formatCount(summary.invalid_rows),
      rest: "",
    },
  } satisfies Record<string, SummaryPart>;
}

// --- people table (owner wording, 17 Nov) ----------------------------------------

type PersonCounts = Pick<
  PersonSummary,
  | "matched"
  | "review_count"
  | "contractor_count"
  | "already_count"
  | "deleted_count"
  | "invalid_count"
>;

export const NO_PEOPLE_MATCH = "No people match these filters.";
export const CONTRACTOR_VIEW_TEXT = "Showing likely contractors.";
export const NO_RECENT_ACTIONS = "No recent actions.";

export function personNameText(person: {
  first_name?: string | null;
  last_name?: string | null;
}): string {
  return (
    [person.first_name, person.last_name].filter(Boolean).join(" ") ||
    NOT_SUPPLIED
  );
}

export function personStatusText(person: PersonCounts): string {
  const parts = person.matched.map(
    (match) =>
      `${formatCount(match.count)} matched to ${sevadarRefText(match.human_ref, match.display_name)}`,
  );
  const counted: Array<[number, string]> = [
    [person.review_count, "to review"],
    [person.contractor_count, "likely contractor"],
    [person.already_count, "already in SIMS"],
    [person.deleted_count, "deleted"],
    [person.invalid_count, "can't be read"],
  ];
  for (const [count, words] of counted) {
    if (count > 0) parts.push(`${formatCount(count)} ${words}`);
  }
  return parts.join(" · ");
}

export function selectedText(count: number): string {
  return `${checkInsText(count)} selected`;
}

export function pageRangeText(from: number, to: number, total: number) {
  return `${formatCount(from)} to ${formatCount(to)} of ${peopleText(total)}`;
}

export function assignWarningText(people: number): string {
  return `For ${formatCount(people)} of the selected people, SIMS suggested someone else.`;
}

export const NOTHING_TO_ASSIGN =
  "None of the selected check-ins are waiting for review.";

export function matchedDeleteText(count: number): string {
  return count === 1
    ? "1 of these check-ins is matched. Deleting it also removes it from the sevadar's attendance."
    : `${formatCount(count)} of these check-ins are matched. Deleting them also removes them from the sevadar's attendance.`;
}

// SIMS names an upload "<file name> <UTC stamp> <hash>"; the stamp and hash stay off screen.
const REVISION_SUFFIX = / \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}Z [0-9a-f]{8}$/;

export function fileOptionText(
  batch: Pick<ImportBatch, "source_revision" | "submitted_at">,
): string {
  const name = batch.source_revision.replace(REVISION_SUFFIX, "");
  const date = formatDisplayDate(batch.submitted_at);
  return date ? `${name} (${date})` : name;
}

export function acceptClearButtonText(people: number): string {
  return `Accept clear matches (${peopleText(people)})`;
}

export function acceptClearApplyText(people: number, rows: number): string {
  return `Match ${peopleText(people)} (${checkInsText(rows)})`;
}

// --- person card -------------------------------------------------------------

export function personCounterText(position: number, total: number): string {
  return `Person ${formatCount(position)} of ${formatCount(total)}`;
}

export function checkInRangeText(
  count: number,
  first: string | null,
  last: string | null,
): string {
  const from = formatDisplayDate(first);
  const to = formatDisplayDate(last);
  if (!from || !to) return checkInsText(count);
  if (from === to) return `${checkInsText(count)}, ${from}`;
  return `${checkInsText(count)}, ${from} to ${to}`;
}

export function taggedText(count: number): string {
  return `Includes ${checkInsText(count)} marked likely contractor.`;
}

// Read by screen readers after a typed value that differs from most of the person's check-ins.
export const DIFFERENT_TEXT =
  "(different from most of this person's check-ins)";

export function correctedText(value: string): string {
  return `Corrected in the old error file: ${value}`;
}

export function matchButtonText(count: number, name: string | null): string {
  const what = count === 1 ? "this check-in" : `all ${checkInsText(count)}`;
  return name ? `Match ${what} to ${name}` : `Match ${what}`;
}

export function nonActiveText(name: string, status: string): string {
  return `${name} is ${status}. Attendance will still be added to their record.`;
}

// Owner wording, 17 Nov.
export const EARLIER_MATCHES_TEXT =
  "Earlier check-ins of this person were matched to:";
export const MATCHED_BEFORE = "Matched before";

export function centreText(name: string): string {
  return `Centre: ${name}`;
}

export function earlierMatchText(
  match: Pick<EarlierMatch, "human_ref" | "display_name" | "mobile">,
): string {
  return [sevadarRefText(match.human_ref, match.display_name), match.mobile]
    .filter(Boolean)
    .join(" · ");
}

export const SIMILAR_NAME = "Similar name";

const SIGNAL_WORDS: Record<string, string> = {
  mobile_exact: "Same mobile",
  email_exact: "Same email",
  first_name_exact: "Same first name",
  last_name_exact: "Same last name",
};

// A fixed order, names before contact details, lets an eye run down a long list.
const REASON_ORDER = [
  "Same first name",
  "Same last name",
  SIMILAR_NAME,
  "Same mobile",
  "Same email",
];

// A similar-name signal carries its similarity ("full_name_similar:0.92"); the value stays off screen.
export function reasonText(signal: string): string | null {
  const code = signal.split(":")[0];
  if (code in SIGNAL_WORDS) return SIGNAL_WORDS[code];
  return code.endsWith("_similar") ? SIMILAR_NAME : null;
}

export function reasonsText(signals: readonly string[]): string[] {
  const words = new Set(
    signals.map(reasonText).filter((word): word is string => word !== null),
  );
  // "Similar name" beside a same first and last name says nothing new.
  if (words.has("Same first name") && words.has("Same last name")) {
    words.delete(SIMILAR_NAME);
  }
  return REASON_ORDER.filter((word) => words.has(word));
}

// --- check-in status and warnings ----------------------------------------------

type StatusRecord = Pick<
  IntakeRecord,
  "state" | "likely_contractor" | "matched_sevadar" | "delete_reason"
>;

const QUEUE_STATES = new Set(["RECEIVED", "UNMATCHED", "SUGGESTIONS_READY"]);

const STATE_WORDS: Record<string, string> = {
  INVALID: "Can't be read",
  ALREADY_RECORDED: "Already in SIMS",
  NOT_A_MATCH: "Not a match",
  NEEDS_INFORMATION: "Needs information",
  TEMPORARY_SUBJECT: "Temporary card",
  SUPERSEDED: "Replaced by a later upload",
  WITHDRAWN: "Withdrawn",
};

export function stateLabel(record: StatusRecord): string {
  if (QUEUE_STATES.has(record.state)) {
    return record.likely_contractor ? "Likely contractor" : "To review";
  }
  if (record.state === "PUBLISHED" || record.state === "MATCHED") {
    const name = record.matched_sevadar?.display_name;
    return name ? `Matched to ${name}` : "Matched";
  }
  if (record.state === "REJECTED") {
    return record.delete_reason
      ? `Deleted: ${deleteReasonLabel(record.delete_reason)}`
      : "Deleted";
  }
  return STATE_WORDS[record.state] ?? "Unknown status";
}

export function alreadyInSimsText(
  name: string,
  eventTime: string | null,
): string {
  const date = formatDisplayDate(eventTime);
  const time = formatDisplayTime(eventTime);
  const when = date && time ? ` (${date}, ${time})` : "";
  return `Already in SIMS: ${name} already has this check-in${when}. Nothing was added.`;
}

type WarningTimes = {
  event_time: string | null;
  event_end_time: string | null;
};

const WARNING_WORDS: Record<string, string> = {
  missing_checkin_time:
    "No check-in time was typed, so this check-in can't be read.",
  invalid_checkin_time:
    "The check-in time is not a date and time SIMS can read, so this check-in can't be read.",
  nonexistent_local_time:
    "The check-in time is in the hour skipped when daylight saving started, so this check-in can't be read.",
  missing_first_name: "No first name was typed.",
  missing_last_name: "No last name was typed.",
  missing_mobile: "No mobile was typed.",
  unreadable_mobile: "The mobile can't be read as a phone number.",
  centre_location_mismatch: "The file names a different centre.",
  invalid_checkout_time:
    "The check-out time can't be read, so SIMS kept the check-in only.",
  checkout_before_checkin:
    "The check-out is before the check-in, so SIMS kept the check-in only.",
  conflicting_duplicate_in_file:
    "The file had this check-in more than once with different details. SIMS kept the first one.",
  missing_source_id:
    "This row had no ID in the file. SIMS made one from the name and mobile.",
};

function repeatedHourText(label: string, value: string | null): string {
  const time = formatDisplayTime(value);
  const which = time ? `the first ${time}` : "the first of the two times";
  return `${label} falls in the hour repeated when daylight saving ended. SIMS used ${which}.`;
}

export function warningText(code: string, times?: WarningTimes): string {
  if (code === "ambiguous_dst_checkin") {
    return repeatedHourText("Time", times?.event_time ?? null);
  }
  if (code === "ambiguous_dst_checkout") {
    return repeatedHourText("Check-out time", times?.event_end_time ?? null);
  }
  return WARNING_WORDS[code] ?? "The file had something unusual in this row.";
}

// --- delete ----------------------------------------------------------------------

export const DELETE_REASONS: ReadonlyArray<{
  value: DeleteReasonCode;
  label: string;
}> = [
  { value: "CONTRACTOR", label: "Contractor" },
  { value: "DELIVERY", label: "Delivery" },
  { value: "VISITOR", label: "Visitor (not a sevadar)" },
  { value: "TEST_OR_JUNK", label: "Test or junk entry" },
  { value: "OTHER", label: "Other" },
];

/** A stored reason is a code, or the operator's own words for Other. */
export function deleteReasonLabel(reason: string): string {
  return DELETE_REASONS.find((item) => item.value === reason)?.label ?? reason;
}

export function deleteButtonText(count: number): string {
  return count === 1 ? "Delete this check-in" : `Delete ${checkInsText(count)}`;
}

export const DELETE_NO_REASON =
  "The check-ins were not deleted: no reason was chosen. Choose a reason and try again.";
export const DELETE_NO_OTHER_TEXT =
  "The check-ins were not deleted: a reason is needed for Other. Type the reason and try again.";

// --- results ---------------------------------------------------------------------

export type ActionSummary = {
  kind: string;
  counts: Partial<Record<string, number>>;
  reason?: string | null;
};

const MATCH_KINDS = new Set(["MATCH", "MATCH_PERSON", "BULK_ASSIGN"]);
export const DELETE_KINDS = new Set(["DELETE", "BULK_DELETE"]);
const BACK_TO_QUEUE = "back in the queue to review.";

function wereAlready(count: number): string {
  const verb = count === 1 ? "was" : "were";
  const them = count === 1 ? "it" : "them";
  return `${verb} already in SIMS, so nothing was added for ${them}.`;
}

function alreadyText(count: number): string {
  return count === 0 ? "" : ` ${formatCount(count)} ${wereAlready(count)}`;
}

function matchText(counts: ActionSummary["counts"], name: string | null) {
  const to = name ? ` to ${name}` : "";
  const sentence = `Matched ${checkInsText(counts.matched ?? 0)}${to}.`;
  return sentence + alreadyText(counts.already_recorded ?? 0);
}

function areBack(count: number): string {
  const verb = count === 1 ? "is" : "are";
  return `${checkInsText(count)} ${verb} ${BACK_TO_QUEUE}`;
}

// An undone delete returns rows to the queue only; an earlier match stays undone.
function undoActionText(counts: ActionSummary["counts"]): string {
  const parts: string[] = [];
  if (counts.undone) parts.push(`Match undone. ${areBack(counts.undone)}`);
  if (counts.restored) parts.push(areBack(counts.restored));
  if (counts.deleted)
    parts.push(`${checkInsText(counts.deleted)} deleted again.`);
  if (counts.tagged) {
    parts.push(
      `Likely contractor mark put back on ${checkInsText(counts.tagged)}.`,
    );
  }
  return parts.join(" ") || "Undone. Nothing needed to change.";
}

function deleteText(action: ActionSummary): string {
  const sentence = `Deleted ${checkInsText(action.counts.deleted ?? 0)}.`;
  return action.reason
    ? `${sentence} Reason: ${deleteReasonLabel(action.reason)}.`
    : sentence;
}

export function actionResultText(
  action: ActionSummary,
  sevadarName: string | null,
): string {
  const { kind, counts } = action;
  if (MATCH_KINDS.has(kind)) return matchText(counts, sevadarName);
  if (DELETE_KINDS.has(kind)) return deleteText(action);
  if (kind === "UNDO_ACTION") return undoActionText(counts);
  if (kind === "UNDO") return `Match undone. ${areBack(counts.undone ?? 0)}`;
  if (kind === "RESTORE") return areBack(counts.restored ?? 0);
  if (kind === "UPLOAD_LINK") {
    const found = counts.already_recorded ?? 0;
    return `${checkInsText(found)} in the upload ${wereAlready(found)}`;
  }
  if (kind === "BULK_ACCEPT") {
    return `Matched ${checkInsText(counts.matched ?? 0)} to their suggested sevadars.${alreadyText(counts.already_recorded ?? 0)}`;
  }
  if (kind === "TAG" || kind === "BULK_TAG") {
    return `Changed the likely contractor mark on ${checkInsText(counts.tagged ?? 0)}.`;
  }
  return "Your last change was saved.";
}

export function uploadSummaryText(summary: UploadSummary): string {
  return [
    `${checkInsText(summary.rows_in_file)} in the file.`,
    `${formatCount(summary.added)} added to the queue.`,
    `${formatCount(summary.already_in_sims)} already in SIMS.`,
    `${formatCount(summary.already_in_queue)} already in the queue.`,
    `${formatCount(summary.duplicates_in_file)} repeated inside the file.`,
    `${formatCount(summary.unreadable)} could not be read.`,
  ].join(" ");
}

export function newMatchesText(people: number): string {
  return `Found suggestions for ${peopleText(people)} who had none.`;
}

type SkipWords = { one: string; many: (count: string) => string };

const SKIP_WORDS: Record<SkipReason, SkipWords> = {
  changed: {
    one: "This check-in changed after you opened it. The screen now shows the latest version.",
    many: (n) =>
      `${n} check-ins changed after you opened them. The screen now shows the latest version.`,
  },
  wrong_state: {
    one: "This check-in was not changed because it was already matched, deleted or undone. The screen now shows the latest version.",
    many: (n) =>
      `${n} check-ins were not changed because they were already matched, deleted or undone. The screen now shows the latest version.`,
  },
  attendance_corrected: {
    one: "This check-in was not changed because its attendance was corrected on the sevadar's record. First void the corrected attendance on that record, then try again.",
    many: (n) =>
      `${n} check-ins were not changed because their attendance was corrected on the sevadar's record. First void the corrected attendance on that record, then try again.`,
  },
  not_in_person: {
    one: "This check-in was not changed because it no longer belongs to this person. The screen now shows the latest version.",
    many: (n) =>
      `${n} check-ins were not changed because they no longer belong to this person. The screen now shows the latest version.`,
  },
  target_not_found: {
    one: "This check-in was not matched because the chosen sevadar was not found. Refresh the page, then choose the sevadar again.",
    many: (n) =>
      `${n} check-ins were not matched because the chosen sevadar was not found. Refresh the page, then choose the sevadar again.`,
  },
  not_clear: {
    one: "This check-in was not matched because its suggestion is no longer clear. Review this person on their own.",
    many: (n) =>
      `${n} check-ins were not matched because their suggestion is no longer clear. Review these people on their own.`,
  },
  duplicate_event: {
    one: "This check-in was not changed because the same check-in is already matched in another row. Nothing more is needed.",
    many: (n) =>
      `${n} check-ins were not changed because the same check-ins are already matched in other rows. Nothing more is needed.`,
  },
};

export function skipReasonText(reason: SkipReason, count = 1): string {
  const words = SKIP_WORDS[reason] ?? SKIP_WORDS.changed;
  return count === 1 ? words.one : words.many(formatCount(count));
}

export function skippedText(skipped: readonly SkippedRow[]): string {
  const counts = new Map<SkipReason, number>();
  for (const row of skipped) {
    counts.set(row.reason, (counts.get(row.reason) ?? 0) + 1);
  }
  return [...counts]
    .map(([reason, count]) => skipReasonText(reason, count))
    .join(" ");
}
