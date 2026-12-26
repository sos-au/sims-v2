import { formatDisplayTime } from "@/lib/utils";
import type { TodaysCountSlot } from "@/lib/todays-count-api";

const WALL_CLOCK = /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})/;

/**
 * The server sends times with the centre's offset. Formatting the wall-clock
 * part as UTC keeps the centre's own time on a signed-out screen, where the
 * browser knows neither the user nor the centre's zone.
 */
export function centreClock(iso: string): string {
  const match = WALL_CLOCK.exec(iso);
  if (!match) return "—";
  return formatDisplayTime(`${match[1]}Z`, "UTC") ?? "—";
}

type SlotTimes = Pick<
  TodaysCountSlot,
  "slot_start" | "slot_end" | "slot_start_zone" | "slot_end_zone"
>;

/**
 * The zone name follows only a time that happens twice that day, the day the
 * clocks go back; a range in one zone names it once, at the end.
 */
export function slotLabel(slot: SlotTimes): string {
  const start = centreClock(slot.slot_start);
  const end = centreClock(slot.slot_end);
  const { slot_start_zone: from, slot_end_zone: to } = slot;
  if (from && from === to) return `${start}–${end} ${to}`;
  const named = (time: string, zone: string | null) =>
    zone ? `${time} ${zone}` : time;
  return `${named(start, from)}–${named(end, to)}`;
}
