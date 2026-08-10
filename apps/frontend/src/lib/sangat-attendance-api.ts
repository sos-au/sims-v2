"use client";

/**
 * Sangat attendance data layer — aggregate congregation headcounts.
 *  - GET   /events?centre_id=              -> Event[] (for the event picker)
 *  - GET   /sangat-attendance?centre_id=&from=&to=  -> { total, items }
 *  - POST  /sangat-attendance              -> record one day's headcount
 *  - PATCH /sangat-attendance/{id}         -> edit an entry
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  SangatAttendanceCreate,
  SangatAttendanceListResponse,
  SangatAttendanceRecord,
  SangatAttendanceUpdate,
  SangatEvent,
} from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

export type {
  SangatAttendanceCreate,
  SangatAttendanceRecord,
  SangatAttendanceUpdate,
} from "@/lib/api-types";

const EVENT_PAGE_SIZE = 500;
const MAX_EVENT_OFFSET = 100_000;

/**
 * Every active event for the centre. No event-type filter: the seeded taxonomy
 * differs per database (demo "SATSANG", legacy "LEGACY-REGS"), and filtering on
 * a code that does not exist makes the backend 404 and empties the picker.
 */
export async function fetchSangatEvents(
  centreId: string | null,
): Promise<SangatEvent[]> {
  const events: SangatEvent[] = [];
  for (let offset = 0; offset <= MAX_EVENT_OFFSET; offset += EVENT_PAGE_SIZE) {
    const { data } = await api.get<SangatEvent[]>("/api/v1/events", {
      params: { centre_id: centreId, limit: EVENT_PAGE_SIZE, offset },
    });
    events.push(...data);
    if (data.length < EVENT_PAGE_SIZE) return events;
  }
  return events;
}

export function useSangatEvents(centreId: string | null) {
  return useQuery({
    queryKey: queryKeys.sangatEvents(centreId),
    enabled: !!centreId,
    staleTime: CACHE_POLICY.operational,
    queryFn: () => fetchSangatEvents(centreId),
  });
}

export function useSangatAttendance(
  centreId: string | null,
  from?: string,
  to?: string,
) {
  return useQuery({
    queryKey: queryKeys.sangatAttendance.list(centreId, from ?? "", to ?? ""),
    enabled: !!centreId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<SangatAttendanceListResponse>(
        "/api/v1/sangat-attendance",
        {
          params: {
            centre_id: centreId,
            ...(from ? { from } : {}),
            ...(to ? { to } : {}),
          },
        },
      );
      return data;
    },
  });
}

/** Download every entry matching the centre/date filters as a CSV. */
export async function downloadSangatAttendanceCsv(
  centreId: string | null,
  from?: string,
  to?: string,
): Promise<void> {
  const res = await api.get("/api/v1/sangat-attendance/export", {
    params: {
      centre_id: centreId,
      ...(from ? { from } : {}),
      ...(to ? { to } : {}),
    },
    responseType: "blob",
  });
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename =
    (match && decodeURIComponent(match[1])) || "sangat_attendance.csv";

  const url = window.URL.createObjectURL(res.data as Blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

export function useCreateSangatAttendance() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: SangatAttendanceCreate) => {
      const { data } = await api.post<SangatAttendanceRecord>(
        "/api/v1/sangat-attendance",
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.sangatAttendance.all });
    },
  });
}

export function useUpdateSangatAttendance(entryId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: SangatAttendanceUpdate) => {
      const { data } = await api.patch<SangatAttendanceRecord>(
        `/api/v1/sangat-attendance/${entryId}`,
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.sangatAttendance.all });
    },
  });
}
