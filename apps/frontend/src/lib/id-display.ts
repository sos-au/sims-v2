export function displayReference(
  humanRef?: string | null,
  legacyId?: number | null,
): string {
  if (humanRef) return humanRef;
  if (legacyId != null) return `#${legacyId}`;
  return "Unavailable";
}
