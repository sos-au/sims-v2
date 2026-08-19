export function displayCorrelation(value?: string | null): string {
  if (!value) return "—";
  return value;
}

/**
 * Builds the deep link to the Activity log, preselected and scoped to one
 * record. Every record's "History" / "Audit trail" action should route
 * through this helper instead of hand-building the query string, so the
 * param names stay in sync with what `activity-log/page.tsx` reads on mount.
 */
export function auditLogHref(
  entityType: string,
  entityId: string,
  centreId?: string | null,
): string {
  const params = new URLSearchParams({
    entity_type: entityType,
    entity_id: entityId,
  });
  if (centreId) params.set("centre_id", centreId);
  return `/settings/activity-log?${params.toString()}`;
}

export interface AuditRowLike {
  id: string;
  correlation_id?: string | null;
  field?: string | null;
}

/**
 * Groups audit rows that share a correlation_id (i.e. rows written together
 * by one `record_field_changes` call) into one entry per mutation. Rows with
 * no correlation_id (legacy/compat-writer rows, or single-field events) stay
 * as their own single-row group so ordering and pagination are unaffected.
 */
export function groupByCorrelation<T extends AuditRowLike>(
  rows: T[],
): T[][] {
  const groups: T[][] = [];
  const byCorrelation = new Map<string, T[]>();
  for (const row of rows) {
    const key = row.correlation_id;
    if (!key) {
      groups.push([row]);
      continue;
    }
    const existing = byCorrelation.get(key);
    if (existing) {
      existing.push(row);
    } else {
      const group: T[] = [row];
      byCorrelation.set(key, group);
      groups.push(group);
    }
  }
  return groups;
}
