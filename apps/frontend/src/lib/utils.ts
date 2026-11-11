import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

const ISO_DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;
const ISO_DATETIME_WITHOUT_ZONE =
  /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/;

type DateValue = string | null | undefined;

let displayTimeZone: string | null = null;
let warnedMissingZone = false;

/** Set once from the current user's database centre zone; null clears it. */
export function setDisplayTimeZone(zone: string | null | undefined): void {
  displayTimeZone = zone || null;
  warnedMissingZone = false;
}

/** Database centre zone. Falls back to UTC (never the browser zone) and warns once. */
export function getDisplayTimeZone(): string {
  if (displayTimeZone) return displayTimeZone;
  if (!warnedMissingZone) {
    warnedMissingZone = true;
    console.warn("Display time zone is not set; showing times in UTC.");
  }
  return "UTC";
}

function hasValidCalendarDate(value: string): boolean {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  if (!match) return false;

  const [, yearText, monthText, dayText] = match;
  const year = Number(yearText);
  const month = Number(monthText);
  const day = Number(dayText);
  const date = new Date(Date.UTC(year, month - 1, day));
  return (
    date.getUTCFullYear() === year &&
    date.getUTCMonth() === month - 1 &&
    date.getUTCDate() === day
  );
}

function parseDateValue(
  value: string,
): { date: Date; dateOnly: boolean } | null {
  if (ISO_DATE_ONLY.test(value)) {
    if (!hasValidCalendarDate(value)) return null;
    const [year, month, day] = value.split("-").map(Number);
    const date = new Date(Date.UTC(year, month - 1, day));
    return { date, dateOnly: true };
  }

  if (!hasValidCalendarDate(value)) return null;
  const isoValue = value.replace(" ", "T");
  const normalised = ISO_DATETIME_WITHOUT_ZONE.test(value)
    ? `${isoValue}Z`
    : isoValue;
  const date = new Date(normalised);
  return Number.isNaN(date.getTime()) ? null : { date, dateOnly: false };
}

function dateTimeParts(value: Date, timeZone?: string): Record<string, number> {
  const zone = timeZone || getDisplayTimeZone();
  const options: Intl.DateTimeFormatOptions = {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  };
  let parts: Intl.DateTimeFormatPart[];
  try {
    parts = new Intl.DateTimeFormat("en-AU", {
      ...options,
      timeZone: zone,
    }).formatToParts(value);
  } catch {
    parts = new Intl.DateTimeFormat("en-AU", {
      ...options,
      timeZone: "UTC",
    }).formatToParts(value);
  }
  return Object.fromEntries(
    parts
      .filter(({ type }) => type !== "literal")
      .map(({ type, value: part }) => [type, Number(part)]),
  );
}

export function getTodayIsoDate(timeZone?: string): string {
  const parts = dateTimeParts(new Date(), timeZone);
  return [parts.year, parts.month, parts.day]
    .map((part, index) =>
      index === 0 ? String(part) : String(part).padStart(2, "0"),
    )
    .join("-");
}

export function toUtcNaiveDateTime(
  localDate: string,
  timeZone?: string,
  endOfDay = true,
): string | null {
  const parsed = parseDateValue(localDate);
  if (!parsed?.dateOnly) return null;

  const target = Date.UTC(
    parsed.date.getUTCFullYear(),
    parsed.date.getUTCMonth(),
    parsed.date.getUTCDate(),
    endOfDay ? 23 : 0,
    endOfDay ? 59 : 0,
    endOfDay ? 59 : 0,
  );
  let candidate = new Date(target);
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const parts = dateTimeParts(candidate, timeZone);
    const localAsUtc = Date.UTC(
      parts.year,
      parts.month - 1,
      parts.day,
      parts.hour,
      parts.minute,
      parts.second,
    );
    const next = new Date(target - (localAsUtc - candidate.getTime()));
    if (next.getTime() === candidate.getTime()) break;
    candidate = next;
  }
  return candidate.toISOString().slice(0, 19);
}

// Fixed tables so browser ICU data (for example "Sept" in en-AU) cannot change
// the text. They match the server exports, which spreadsheets recognise.
const SHORT_MONTHS = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
] as const;
const LONG_MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
] as const;

const pad2 = (value: number) => String(value).padStart(2, "0");

function clockText(parts: Record<string, number>): string {
  const hour12 = parts.hour % 12 || 12;
  return `${pad2(hour12)}:${pad2(parts.minute)} ${parts.hour < 12 ? "am" : "pm"}`;
}

type DateStyle = "short" | "long" | "datetime" | "time";

function formatDateValue(
  value: DateValue,
  style: DateStyle,
  timeZone?: string,
): string | null {
  if (!value) return null;

  const parsed = parseDateValue(value);
  if (!parsed) return null;

  const parts = dateTimeParts(
    parsed.date,
    parsed.dateOnly ? "UTC" : timeZone || getDisplayTimeZone(),
  );
  const month = parts.month - 1;
  if (style === "time") return clockText(parts);
  if (style === "long") {
    return `${parts.day} ${LONG_MONTHS[month]} ${parts.year}`;
  }
  const date = `${pad2(parts.day)} ${SHORT_MONTHS[month]} ${parts.year}`;
  return style === "datetime" ? `${date}, ${clockText(parts)}` : date;
}

/** Written-month UI dates (02 Aug 2026), never numeric. API/storage values remain ISO. */
export function formatDisplayDate(
  value: DateValue,
  timeZone?: string,
): string | null {
  return formatDateValue(value, "short", timeZone);
}

export function formatDisplayDateLong(
  value: DateValue,
  timeZone?: string,
): string | null {
  return formatDateValue(value, "long", timeZone);
}

export function formatDisplayDateTime(
  value: DateValue,
  timeZone?: string,
): string | null {
  return formatDateValue(value, "datetime", timeZone);
}

export function formatDisplayTime(
  value: DateValue,
  timeZone?: string,
): string | null {
  return formatDateValue(value, "time", timeZone);
}

export function formatTimeRange(
  start: DateValue,
  end: DateValue,
  timeZone?: string,
): string {
  const startTime = formatDisplayTime(start, timeZone) ?? "";
  if (!end) return startTime;
  const endTime = formatDisplayTime(end, timeZone) ?? "";
  const endDate = formatDisplayDate(end, timeZone);
  const sameDay = endDate === formatDisplayDate(start, timeZone);
  return `${startTime} – ${endTime}${sameDay || !endDate ? "" : ` (${endDate})`}`;
}

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
