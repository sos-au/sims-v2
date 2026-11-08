import { formatDisplayDate, formatDisplayDateTime } from "@/lib/utils";

const CANONICAL_UUID_RE =
  /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;

export function displayCorrelation(value?: string | null): string {
  if (!value) return "—";
  return CANONICAL_UUID_RE.test(value) ? "Reference unavailable" : value;
}

/**
 * Builds the deep link to the Activity log with a safe human reference.
 * Every record's "History" / "Audit trail" action should route
 * through this helper instead of hand-building the query string, so the
 * param names stay in sync with what `activity-log/page.tsx` reads on mount.
 */
export function auditLogHref(
  entityType: string,
  entityReference?: string | null,
): string {
  const params = new URLSearchParams({
    entity_type: entityType,
  });
  if (entityReference) params.set("entity_reference", entityReference);
  return `/settings/activity-log?${params.toString()}`;
}

const DATE_FIELDS = new Set([
  "attendance_date",
  "confirmed_at",
  "document_date",
  "end_date",
  "expiry_date",
  "induction_completed_at",
  "opens_at",
  "original_waitlisted_at",
  "seva_continuous_start_date",
  "start_date",
  "target_close_at",
]);
const DATETIME_FIELDS = new Set([
  "attempted_at",
  "created_at",
  "end_time",
  "expires_at",
  "last_attended",
  "removed_at",
  "start_time",
  "updated_at",
]);

export function formatAuditValue(
  field: string | null | undefined,
  value: string | null | undefined,
): string {
  if (!value) return "—";
  if (DATETIME_FIELDS.has(field ?? "")) {
    return formatDisplayDateTime(value) ?? value;
  }
  if (DATE_FIELDS.has(field ?? "")) {
    return formatDisplayDate(value) ?? value;
  }
  return value;
}
