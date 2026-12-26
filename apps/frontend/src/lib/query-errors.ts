/** Plain-language mapping for saved-query runner errors (design spec). */

export function extractErrorDetail(err: unknown): string {
  const e = err as {
    response?: { data?: { detail?: unknown } };
    message?: string;
  } | null;
  const detail = e?.response?.data?.detail;
  if (typeof detail === "string") return detail;
  return e?.message ?? "The query didn’t run.";
}

export function plainQueryError(detail: string): string {
  if (/only select/i.test(detail)) {
    return "Only SELECT queries can run here. Start the query with SELECT.";
  }
  const table = /no such table:\s*([^\s]+)/i.exec(detail);
  if (table) {
    return `There is no table called “${table[1]}”. Check Tables for the names you can query.`;
  }
  const column = /no such column:\s*([^\s]+)/i.exec(detail);
  if (column) {
    return `There is no column called “${column[1]}”. Check Tables for the columns you can use.`;
  }
  return detail.replace(/^Query error:\s*/i, "");
}
