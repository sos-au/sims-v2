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

export interface SangatEvent {
  id: string;
  centre_id: string;
  event_type_id: string;
  name: string;
  start_date: string | null;
  end_date: string | null;
  is_active: boolean;
  notes: string | null;
}

export interface SangatAttendanceRecord {
  id: string;
  event_id: string;
  event_name: string;
  centre_id: string;
  attendance_date: string;
  cars: number;
  adults_main_hall: number;
  adults_family_area: number;
  children_family_area: number;
  children_story_time: number;
  children_life_talk: number;
  sangat_in_buses: number;
  total_adults: number;
  total_children: number;
  comments: string | null;
}

export interface SangatAttendanceCreate {
  event_id: string;
  attendance_date: string;
  cars: number;
  adults_main_hall: number;
  adults_family_area: number;
  children_family_area: number;
  children_story_time: number;
  children_life_talk: number;
  sangat_in_buses: number;
  comments?: string | null;
}

export type SangatAttendanceUpdate = Partial<
  Omit<SangatAttendanceCreate, "event_id">
>;

export function useSangatEvents(centreId: string | null) {
  return useQuery({
    queryKey: ["sangat-events", centreId],
    enabled: !!centreId,
    queryFn: async () => {
      const { data } = await api.get<SangatEvent[]>("/api/v1/events", {
        params: { centre_id: centreId, event_type: "REGS" },
      });
      return data;
    },
  });
}

export function useSangatAttendance(
  centreId: string | null,
  from?: string,
  to?: string,
) {
  return useQuery({
    queryKey: ["sangat-attendance", centreId, from ?? "", to ?? ""],
    enabled: !!centreId,
    queryFn: async () => {
      const { data } = await api.get<{
        total: number;
        items: SangatAttendanceRecord[];
      }>("/api/v1/sangat-attendance", {
        params: {
          centre_id: centreId,
          ...(from ? { from } : {}),
          ...(to ? { to } : {}),
        },
      });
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
      qc.invalidateQueries({ queryKey: ["sangat-attendance"] });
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
      qc.invalidateQueries({ queryKey: ["sangat-attendance"] });
    },
  });
}
