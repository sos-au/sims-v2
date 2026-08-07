const INTERNAL_UUID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const INTERNAL_UUID_GLOBAL =
  /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi;

export function redactInternalUuid(value?: string | null): string | null {
  if (!value) return value ?? null;
  return value.replace(INTERNAL_UUID_GLOBAL, "Internal reference");
}

export function displayCorrelation(value?: string | null): string {
  if (!value) return "—";
  return INTERNAL_UUID.test(value) ? "Internal trace" : value;
}
