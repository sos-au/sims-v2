import api from "@/lib/api";
import type { SangatEvent } from "@/lib/api-types";

const EVENT_SELECTOR_LIMIT = 500;
const SANGAT_ATTENDANCE_EVENT_TYPE = "REGS";

export async function fetchSangatEvents(
  centreId: string | null,
): Promise<SangatEvent[]> {
  const params = {
    centre_id: centreId,
    event_type: SANGAT_ATTENDANCE_EVENT_TYPE,
    limit: EVENT_SELECTOR_LIMIT,
    offset: 0,
  };
  const { data: events } = await api.get<SangatEvent[]>("/api/v1/events", {
    params,
  });
  if (events.length < EVENT_SELECTOR_LIMIT) return events;

  const { data: overflow } = await api.get<SangatEvent[]>("/api/v1/events", {
    params: { ...params, limit: 1, offset: EVENT_SELECTOR_LIMIT },
  });
  if (overflow.length > 0) {
    throw new Error("Too many active regular events for attendance selection");
  }
  return events;
}
