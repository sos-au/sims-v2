"use client";

/**
 * Attendance data layer — a sevadar's attendance history + recording.
 *  - GET  /sevadars/{id}/attendance  -> { total, summary, items }
 *  - POST /sevadars/{id}/attendance  -> record one attendance row (check-in)
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  AttendanceCorrectRequest,
  AttendanceCreate,
  AttendanceDashboard,
  AttendanceListResponse,
  AttendanceRecord,
  AttendanceTodayStatus,
  AttendanceVoidRequest,
  QrCheckInPreviewResponse,
  QrCredentialCheckInRequest,
  QrCredentialPreviewRequest,
  QrCredentialResolveRequest,
  QrCredentialResolveResponse,
} from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { centreScopeEnabled, centreScopeParams } from "@/lib/centre-scope";
import { queryKeys } from "@/lib/query-keys";

export function useAttendance(
  sevadarId: string | undefined,
  params?: {
    limit?: number;
    offset?: number;
    from?: string | null;
    to?: string | null;
    enabled?: boolean;
  },
) {
  const { limit = 100, offset = 0, from = null, to = null } = params ?? {};
  return useQuery({
    queryKey: queryKeys.attendance.history(
      sevadarId,
      limit,
      offset,
      from ?? "",
      to ?? "",
    ),
    enabled: !!sevadarId && params?.enabled !== false,
    staleTime: CACHE_POLICY.operational,
    placeholderData: (prev) => prev,
    queryFn: async () => {
      const { data } = await api.get<AttendanceListResponse>(
        `/api/v1/sevadars/${sevadarId}/attendance`,
        {
          params: {
            limit,
            offset,
            ...(from ? { from } : {}),
            ...(to ? { to } : {}),
          },
        },
      );
      return data;
    },
  });
}

export function useRecordAttendance(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: AttendanceCreate) => {
      const { data } = await api.post<AttendanceRecord>(
        `/api/v1/sevadars/${sevadarId}/attendance`,
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.attendance.all });
      qc.invalidateQueries({ queryKey: queryKeys.attendance.today(sevadarId) });
      // The centre dashboard and the today roll-up are keyed separately, so a
      // new record is invisible on those screens without these.
      qc.invalidateQueries({ queryKey: queryKeys.attendance.dashboardAll });
      qc.invalidateQueries({ queryKey: queryKeys.attendance.todayAll });
    },
  });
}

/** Today's check-in state for the check-in/out button. */
export function useAttendanceToday(sevadarId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.attendance.today(sevadarId),
    enabled: !!sevadarId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<AttendanceTodayStatus>(
        `/api/v1/sevadars/${sevadarId}/attendance/today`,
      );
      return data;
    },
  });
}

/** Close today's open check-in (sets end_time). */
export function useCheckoutAttendance(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data } = await api.post<AttendanceRecord>(
        `/api/v1/sevadars/${sevadarId}/attendance/checkout`,
        {},
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.attendance.all });
      qc.invalidateQueries({ queryKey: queryKeys.attendance.today(sevadarId) });
      qc.invalidateQueries({ queryKey: queryKeys.attendance.dashboardAll });
      qc.invalidateQueries({ queryKey: queryKeys.attendance.todayAll });
    },
  });
}

export function useVoidAttendance(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      attendanceId,
      body,
    }: {
      attendanceId: string;
      body: AttendanceVoidRequest;
    }) => {
      const { data } = await api.post<AttendanceRecord>(
        `/api/v1/sevadars/${sevadarId}/attendance/${attendanceId}/void`,
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.attendance.all });
      qc.invalidateQueries({ queryKey: queryKeys.attendance.today(sevadarId) });
      qc.invalidateQueries({ queryKey: queryKeys.attendance.dashboardAll });
    },
  });
}

export function useCorrectAttendance(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      attendanceId,
      body,
    }: {
      attendanceId: string;
      body: AttendanceCorrectRequest;
    }) => {
      const { data } = await api.post<AttendanceRecord>(
        `/api/v1/sevadars/${sevadarId}/attendance/${attendanceId}/correct`,
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.attendance.all });
      qc.invalidateQueries({ queryKey: queryKeys.attendance.today(sevadarId) });
      qc.invalidateQueries({ queryKey: queryKeys.attendance.dashboardAll });
    },
  });
}

export function useResolveQrCredential() {
  return useMutation({
    mutationFn: async (body: QrCredentialResolveRequest) => {
      const { data } = await api.post<QrCredentialResolveResponse>(
        "/api/v1/qr-credentials/resolve",
        body,
      );
      return data;
    },
  });
}

export function usePreviewQrCredential() {
  return useMutation({
    mutationFn: async (body: QrCredentialPreviewRequest) => {
      const { data } = await api.post<QrCheckInPreviewResponse>(
        "/api/v1/qr-credentials/preview",
        body,
      );
      return data;
    },
    retry: false,
  });
}

export function useQrCheckIn() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: QrCredentialCheckInRequest) => {
      const { data } = await api.post<AttendanceRecord>(
        "/api/v1/qr-credentials/check-in",
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.attendance.all });
      qc.invalidateQueries({ queryKey: queryKeys.attendance.todayAll });
      qc.invalidateQueries({ queryKey: queryKeys.attendance.dashboardAll });
    },
  });
}
export function useQrCheckOut() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: QrCredentialCheckInRequest) => {
      const { data } = await api.post<AttendanceRecord>(
        "/api/v1/qr-credentials/check-out",
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.attendance.all });
      qc.invalidateQueries({ queryKey: queryKeys.attendance.todayAll });
      qc.invalidateQueries({ queryKey: queryKeys.attendance.dashboardAll });
    },
  });
}

export interface DashboardParams {
  centreId: string | null;
  allCentres?: boolean;
  enabled?: boolean;
  from?: string | null;
  to?: string | null;
  sevaAreaId?: string | null;
  sevadarId?: string | null;
  category?: string | null;
  eventTypeId?: string | null;
}

export function useAttendanceDashboard(p: DashboardParams) {
  return useQuery({
    queryKey: queryKeys.attendance.dashboard(
      p.centreId,
      p.from ?? "",
      p.to ?? "",
      p.sevaAreaId ?? "",
      p.sevadarId ?? "",
      p.category ?? "",
      p.eventTypeId ?? "",
    ),
    enabled:
      centreScopeEnabled(p.centreId, p.allCentres ?? false) &&
      p.enabled !== false,
    staleTime: CACHE_POLICY.operational,
    placeholderData: p.enabled === false ? undefined : (prev) => prev,
    queryFn: async () => {
      const { data } = await api.get<AttendanceDashboard>(
        "/api/v1/attendance/dashboard",
        {
          params: {
            ...centreScopeParams(p.centreId),
            top: 2000,
            ...(p.from ? { from: p.from } : {}),
            ...(p.to ? { to: p.to } : {}),
            ...(p.sevaAreaId ? { seva_area_id: p.sevaAreaId } : {}),
            ...(p.sevadarId ? { sevadar_id: p.sevadarId } : {}),
            ...(p.category ? { category: p.category } : {}),
            ...(p.eventTypeId ? { event_type_id: p.eventTypeId } : {}),
          },
        },
      );
      return data;
    },
  });
}

/** Download the dashboard's current filtered view as a CSV (one row per
 *  sevadar: total sessions + a per-month breakdown). */
export async function downloadAttendanceCsv(p: DashboardParams): Promise<void> {
  const res = await api.get("/api/v1/attendance/dashboard/export", {
    params: {
      centre_id: p.centreId,
      ...(p.from ? { from: p.from } : {}),
      ...(p.to ? { to: p.to } : {}),
      ...(p.sevaAreaId ? { seva_area_id: p.sevaAreaId } : {}),
      ...(p.sevadarId ? { sevadar_id: p.sevadarId } : {}),
      ...(p.category ? { category: p.category } : {}),
      ...(p.eventTypeId ? { event_type_id: p.eventTypeId } : {}),
    },
    responseType: "blob",
  });
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename = (match && decodeURIComponent(match[1])) || "attendance.csv";

  const url = window.URL.createObjectURL(res.data as Blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

/** Download attendance register rows (one row per check-in/out; Spec 10 RPT-08). */
export async function downloadAttendanceRegisterCsv(
  p: DashboardParams,
): Promise<void> {
  const res = await api.get("/api/v1/attendance/register/export", {
    params: {
      centre_id: p.centreId,
      ...(p.from ? { from: p.from } : {}),
      ...(p.to ? { to: p.to } : {}),
      ...(p.sevaAreaId ? { seva_area_id: p.sevaAreaId } : {}),
      ...(p.sevadarId ? { sevadar_id: p.sevadarId } : {}),
      ...(p.category ? { category: p.category } : {}),
      ...(p.eventTypeId ? { event_type_id: p.eventTypeId } : {}),
    },
    responseType: "blob",
  });
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename =
    (match && decodeURIComponent(match[1])) || "attendance_register.csv";

  const url = window.URL.createObjectURL(res.data as Blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}
