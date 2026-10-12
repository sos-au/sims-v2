/**
 * Helpers for centre-scoped list queries. When "All" is selected, omit
 * centre_id so the API returns every centre the caller can access.
 */

export function centreScopeEnabled(
  centreId: string | null | undefined,
  allCentres = false,
): boolean {
  return Boolean(centreId) || allCentres;
}

/** Axios/query params: include centre_id only for a specific centre. */
export function centreScopeParams(
  centreId: string | null | undefined,
): { centre_id?: string } {
  return centreId ? { centre_id: centreId } : {};
}
