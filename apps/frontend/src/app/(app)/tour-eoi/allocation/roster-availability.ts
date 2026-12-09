export function rosterAvailabilityLabel(value: string | null | undefined) {
  switch (value) {
    case "yes":
      return "All dates";
    case "partial":
      return "Partial";
    case "no":
      return "Unavailable";
    default:
      return "Not recorded";
  }
}
