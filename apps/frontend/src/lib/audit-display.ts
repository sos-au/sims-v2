export function displayCorrelation(value?: string | null): string {
  if (!value) return "—";
  return value;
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
