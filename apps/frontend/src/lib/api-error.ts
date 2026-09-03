/**
 * Readable messages from API errors.
 *
 * FastAPI returns two shapes under `detail`: a plain string for an explicit
 * `HTTPException`, and a list of objects for a Pydantic 422. Callers that read
 * only the string shape silently fall back to a generic message on every field
 * validation failure, which is the common case.
 */

/** Cap the toast: a request can fail every field at once. */
const MAX_LISTED_ERRORS = 4;

interface ValidationItem {
  loc?: unknown;
  msg?: unknown;
}

/** "body" and array indexes are noise; the last named segment is the field. */
function fieldLabel(loc: unknown): string | null {
  if (!Array.isArray(loc)) return null;
  const named = loc.filter(
    (part): part is string => typeof part === "string" && part !== "body",
  );
  const field = named[named.length - 1];
  if (!field) return null;
  const words = field.replace(/_/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function describe(item: ValidationItem): string | null {
  const msg = typeof item.msg === "string" ? item.msg.trim() : "";
  if (!msg) return null;
  const label = fieldLabel(item.loc);
  return label ? `${label}: ${msg}` : msg;
}

export function formatApiError(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })
    ?.response?.data?.detail;

  if (typeof detail === "string" && detail.trim()) return detail.trim();

  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => describe((item ?? {}) as ValidationItem))
      .filter((item): item is string => item !== null);
    if (messages.length === 0) return fallback;
    const shown = messages.slice(0, MAX_LISTED_ERRORS);
    const hidden = messages.length - shown.length;
    return hidden > 0
      ? `${shown.join("; ")} (and ${hidden} more)`
      : shown.join("; ");
  }

  return fallback;
}
