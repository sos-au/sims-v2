/** UI labels for attendance correction actions — rename here only. */
import { formatDisplayDate, formatDisplayTime } from "@/lib/utils";

type DateValue = string | null | undefined;

export const ATTENDANCE_VOID_ACTION_LABEL = "Void";

export const ATTENDANCE_CORRECT_ACTION_LABEL = "Correct times";

const HIDDEN_SEVA_AREA = "attendance register";

export function visibleSevaArea(
  name: string | null | undefined,
): string | null {
  const trimmed = name?.trim();
  if (!trimmed || trimmed.toLowerCase() === HIDDEN_SEVA_AREA) return null;
  return trimmed;
}

/** A check-out on a later local day, or equal to check-in, is shown as not checked out. */
export function attendanceSessionParts(
  start: DateValue,
  end: DateValue | null | undefined,
  duration: string | null,
  timeZone?: string,
): string[] {
  const checkIn = `Check-in ${formatDisplayTime(start, timeZone) ?? ""}`;
  const sameDay =
    !!end &&
    formatDisplayDate(end, timeZone) === formatDisplayDate(start, timeZone);
  const endTime = sameDay ? formatDisplayTime(end, timeZone) : null;
  if (!endTime || endTime === formatDisplayTime(start, timeZone)) {
    return [checkIn, "Not checked out"];
  }
  const parts = [checkIn, `Check-out ${endTime}`];
  if (duration) parts.push(duration);
  return parts;
}

export function attendanceSessionText(
  start: DateValue,
  end: DateValue | null | undefined,
  duration: string | null,
  timeZone?: string,
): string {
  return attendanceSessionParts(start, end, duration, timeZone).join(" · ");
}
