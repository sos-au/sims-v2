type Can = (permission: string | string[]) => boolean;

/**
 * The first workspace the user may open. The attendance import and today's
 * count work on the database centre only, so they take `canImport` (see
 * useImportCan), not `can`.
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
  if (can("tour_eoi.read")) return "/tour-eoi";
  if (canImport("todays_count.breakdown")) return "/todays_count";
  return "/settings";
}

/** Only these workspace routes are available to a tour-only account. */
export function isTourWorkspacePath(pathname: string) {
  return (
    pathname === "/tour-eoi" ||
    pathname === "/tour-prashad" ||
    pathname === "/tour-eoi/allocation" ||
    /^\/tour-eoi\/allocation\/(melbourne|sydney|perth)\/[a-zA-Z0-9_-]{1,36}$/.test(
      pathname,
    )
  );
}
