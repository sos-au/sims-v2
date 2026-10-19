"use client";

/**
 * Sangat attendance data layer — aggregate congregation headcounts.
 *  - GET   /sangat-attendance?centre_id=&from=&to=  -> { total, items }
 *  - POST  /sangat-attendance              -> record one day's headcount
 *  - PATCH /sangat-attendance/{id}         -> edit an entry
 *  - DELETE /sangat-attendance/{id}        -> delete an entry
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  SangatAttendanceCreate,
  SangatAttendanceListResponse,
  SangatAttendanceRecord,
  SangatAttendanceUpdate,
} from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { centreScopeEnabled, centreScopeParams } from "@/lib/centre-scope";
import { queryKeys } from "@/lib/query-keys";

export type {
  SangatAttendanceCreate,
  SangatAttendanceRecord,
  SangatAttendanceUpdate,
} from "@/lib/api-types";

export function useSangatAttendance(
  centreId: string | null,
  from?: string,
  to?: string,
  offset = 0,
  limit = 100,
  allCentres = false,
) {
  return useQuery({
    queryKey: queryKeys.sangatAttendance.list(
      centreId,
      from ?? "",
      to ?? "",
      offset,
      limit,
    ),
    enabled: centreScopeEnabled(centreId, allCentres),
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<SangatAttendanceListResponse>(
        "/api/v1/sangat-attendance",
        {
          params: {
            ...centreScopeParams(centreId),
            ...(from ? { from } : {}),
            ...(to ? { to } : {}),
            offset,
            limit,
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

export function useDeleteSangatAttendance() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (entryId: string) => {
      await api.delete(`/api/v1/sangat-attendance/${entryId}`);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.sangatAttendance.all });
    },
  });
}
