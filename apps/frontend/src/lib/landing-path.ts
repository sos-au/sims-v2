type Can = (permission: string | string[]) => boolean;

/**
 * The first workspace the user may open. The attendance import works on the
 * database centre only, so it takes `canImport` (see useImportCan), not `can`.
 */
export function landingPath(
  can: Can,
  isQrOnly = false,
  canImport: Can = () => false,
): string {
  if (isQrOnly) return "/check-in";
  if (can("sangat.read")) return "/sangat";
  if (can("waitlist.read")) return "/waitlist";
  if (can("sevadar.read")) return "/sevadars";
  if (can("sangat_attendance.read")) return "/sangat-attendance";
  if (canImport("attendance_import.read")) return "/attendance-intake";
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
