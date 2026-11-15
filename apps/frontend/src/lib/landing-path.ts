export function landingPath(
  can: (permission: string | string[]) => boolean,
  isQrOnly = false,
): string {
  if (isQrOnly) return "/check-in";
  if (can("sangat.read")) return "/sangat";
  if (can("waitlist.read")) return "/waitlist";
  if (can("sevadar.read")) return "/sevadars";
  if (can("sangat_attendance.read")) return "/sangat-attendance";
  if (can("attendance_import.read")) return "/attendance-intake";
  if (can("seva_demand.read")) return "/allocation";
  if (can("rotation.read")) return "/rotation";
  if (can("id_cards.read")) return "/id-cards";
  if (
    can([
      "reports.allocation.read",
      "reports.attendance.read",
      "reports.certificate.read",
      "reports.induction.read",
      "reports.seva.read",
    ])
  ) {
    return "/reports";
  }
  return "/settings";
}
