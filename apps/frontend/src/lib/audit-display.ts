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

/** Server-written display text, or a dash when the cell is empty. */
export function displayCell(value?: string | null): string {
  return value && value.trim() ? value : "—";
}

/** Name for a record type code that the server's option list does not carry. */
export function plainRecordName(code: string): string {
  const words = code.replace(/_/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}
