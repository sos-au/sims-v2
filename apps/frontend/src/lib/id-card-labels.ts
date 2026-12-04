/**
 * Plain words for ID card statuses and the profile's card history. Screens
 * never show the status or event codes themselves.
 */
import type { CardHistory, IdCardStatus } from "@/lib/api-types";
import { formatDisplayDateTime } from "@/lib/utils";

type HistoryItem = CardHistory["items"][number];
type HistoryCounts = CardHistory["counts"];

export const ID_CARD_STATUS_LABEL: Record<IdCardStatus, string> = {
  DRAFT: "Not printed",
  PRINTED: "Printed",
  ACTIVE: "Given to sevadar",
  DAMAGED: "Damaged",
  RETURNED: "Returned",
  REVOKED: "Revoked",
  DAMAGED_RETURNED: "Card damaged and returned",
  LOST: "Lost",
  REPLACED: "Replaced",
  CANCELLED: "Cancelled",
};

export const LIVE_ID_CARD_STATUSES: readonly IdCardStatus[] = [
  "DRAFT",
  "PRINTED",
  "ACTIVE",
  "DAMAGED",
];

export type CardTagTone = "grey" | "blue" | "green" | "amber" | "red";
export type CardStatusTag = {
  text: string;
  tone: CardTagTone;
  /** The card no longer works at check-in, so the card view is greyed. */
  outOfUse: boolean;
};

const LIVE_TAGS: Partial<Record<IdCardStatus, [string, CardTagTone]>> = {
  DRAFT: ["Not printed yet", "grey"],
  PRINTED: ["Printed, not given yet", "blue"],
  ACTIVE: ["In use", "green"],
  DAMAGED: ["Damaged", "amber"],
};

/** The plain tag shown under the card view for the card's status. */
export function cardStatusTag(status: IdCardStatus): CardStatusTag {
  const live = LIVE_TAGS[status];
  if (live) return { text: live[0], tone: live[1], outOfUse: false };
  if (status === "REVOKED") {
    return { text: "Revoked", tone: "red", outOfUse: true };
  }
  return {
    text: `No longer in use: ${idCardStatusLabel(status)}`,
    tone: "amber",
    outOfUse: true,
  };
}

export const QR_RESET_REASON_LABEL = {
  CARD_DAMAGED_RETURNED: "Card damaged and returned",
  CARD_LOST: "Card lost",
  OTHER: "Other",
} as const;

const REPRINT_REASON_LABEL: Record<string, string> = { DAMAGED: "Damaged" };
const PRINT_FORMAT_LABEL: Record<string, string> = {
  PDF: "PDF",
  BADGY: "Badgy",
};
// Older events carry no status of their own; these types each mean one status.
const EVENT_STATUS: Record<string, IdCardStatus> = {
  RETURNED: "RETURNED",
  DAMAGED: "DAMAGED",
};

function isStatus(value: string): value is IdCardStatus {
  return Object.hasOwn(ID_CARD_STATUS_LABEL, value);
}

export function idCardStatusLabel(status: string): string {
  return isStatus(status) ? ID_CARD_STATUS_LABEL[status] : "Status not known";
}

function formatLabel(format: string | null | undefined): string {
  return (format && PRINT_FORMAT_LABEL[format]) || "format not known";
}

function codeLabel(item: HistoryItem): string | null {
  const code = item.reason_code;
  if (!code || code === "OTHER") return null;
  if (
    item.event_type === "QR_RESET" &&
    Object.hasOwn(QR_RESET_REASON_LABEL, code)
  ) {
    return QR_RESET_REASON_LABEL[code as keyof typeof QR_RESET_REASON_LABEL];
  }
  // A reprint stores its reason text; SIMS writes a fuller one after a reset.
  if (item.event_type === "REPRINTED")
    return item.reason?.trim() || (REPRINT_REASON_LABEL[code] ?? null);
  return null;
}

function reasonText(item: HistoryItem): string | null {
  return codeLabel(item) ?? (item.reason?.trim() || null);
}

function reprintAction(item: HistoryItem): string {
  const base = `Reprinted (${formatLabel(item.print_format)})`;
  if (item.same_qr_code === true) return `${base} using the same QR code`;
  if (item.same_qr_code === false) return `${base} using a new QR code`;
  return base;
}

const FIXED_ACTION: Record<string, string> = {
  ISSUED: "Card created",
  QR_RESET: "QR code reset",
  QR_RESET_UNDONE: "QR code reset undone",
  REVOKED: "Card revoked",
  REINSTATED: "Card reinstated",
  NEW_CARD_ISSUED: "New card issued",
  HANDED_OVER: "Given to sevadar",
};

function actionText(item: HistoryItem): string {
  if (item.event_type === "MARKED_PRINTED") {
    return `Printed (${formatLabel(item.print_format)})`;
  }
  if (item.event_type === "REPRINTED") return reprintAction(item);
  const fixed = FIXED_ACTION[item.event_type];
  if (fixed) return fixed;
  const status = EVENT_STATUS[item.event_type] ?? item.card_status;
  return `Status set to ${idCardStatusLabel(status)}`;
}

function endSentence(text: string): string {
  return /[.!?]$/.test(text) ? text : `${text}.`;
}

function commentSentence(item: HistoryItem): string {
  const actor = item.actor_name?.trim();
  const text = item.reason?.trim();
  const head = actor ? `Comment added by ${actor}` : "Comment added";
  return text ? `${head}: ${endSentence(text)}` : `${head}.`;
}

/**
 * The newest comment event that carries this text: who added the card's latest
 * comment and when. A comment from the import has no event, so this is null.
 */
export function latestCommentEvent(
  items: readonly HistoryItem[],
  comment: string | null | undefined,
): HistoryItem | null {
  const text = comment?.trim();
  if (!text) return null;
  const matches = items.filter(
    (item) => item.event_type === "COMMENT" && item.reason?.trim() === text,
  );
  return matches.reduce<HistoryItem | null>(
    (newest, item) =>
      !newest || item.occurred_at > newest.occurred_at ? item : newest,
    null,
  );
}

/** One plain sentence for a history row, without its date. */
export function historySentence(item: HistoryItem): string {
  if (item.event_type === "COMMENT") return commentSentence(item);
  const actor = item.actor_name?.trim();
  const action = actor ? `${actionText(item)} by ${actor}` : actionText(item);
  const reason = reasonText(item);
  const sentence = `${action}.`;
  return reason ? `${sentence} Reason: ${endSentence(reason)}` : sentence;
}

/** When the event happened, in the centre's time zone. */
export function historyWhen(occurredAt: string, timeZone: string): string {
  return formatDisplayDateTime(occurredAt, timeZone) ?? occurredAt;
}

/** The date and time in the centre's time zone, then the sentence. */
export function historyRow(item: HistoryItem, timeZone: string): string {
  return `${historyWhen(item.occurred_at, timeZone)}. ${historySentence(item)}`;
}

const SUMMARY_PARTS: ReadonlyArray<[keyof HistoryCounts, string]> = [
  ["printed", "Printed"],
  ["reprinted", "Reprinted"],
  ["qr_reset", "QR code reset"],
  ["revoked", "Card revoked"],
  ["reinstated", "Card reinstated"],
  ["new_card_issued", "New card issued"],
];

export function historySummary(counts: HistoryCounts): string {
  const parts = SUMMARY_PARTS.filter(([key]) => counts[key] > 0).map(
    ([key, label]) =>
      `${label} ${counts[key]} ${counts[key] === 1 ? "time" : "times"}.`,
  );
  return parts.length > 0
    ? parts.join(" ")
    : "This card has not been printed yet.";
}

export function handoverLabel(handedTo: string | null | undefined): string {
  if (handedTo === "SELF") return "The sevadar";
  if (handedTo === "OTHER") return "Someone else";
  return "—";
}
