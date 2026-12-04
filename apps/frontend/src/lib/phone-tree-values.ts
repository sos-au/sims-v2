/** Display a nullable PhoneTree Yes/No response without collapsing No into blank. */
export function phoneTreeYesNoLabel(
  value: boolean | null | undefined,
): "Yes" | "No" | "—" {
  if (value == null) return "—";
  return value ? "Yes" : "No";
}
