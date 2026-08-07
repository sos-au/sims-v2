const INTERNAL_UUID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function redactInternalUuid(value?: string | null): string | null {
  if (!value) return value ?? null;
  return INTERNAL_UUID.test(value) ? "Internal reference" : value;
}

export function displayCorrelation(value?: string | null): string {
  if (!value) return "—";
  return INTERNAL_UUID.test(value) ? "Internal trace" : value;
}
