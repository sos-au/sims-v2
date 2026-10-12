"use client";

/**
 * Sevadar Attendance Report API (Spec 10 RPT-01).
 */
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { centreScopeEnabled } from "@/lib/centre-scope";
import { queryKeys } from "@/lib/query-keys";

export interface SevadarAttendanceReportRow {
  sevadar_id: string;
  sangat_id: string;
  centre_id: string;
  sevadar_name: string;
  phone: string | null;
  email: string | null;
  emergency_contact: string | null;
  suburb: string | null;
  postcode: string | null;
  age: number | null;
  gender: string | null;
  attendance_count: number;
  last_attended: string | null;
  status: string;
  card_id: string | null;
  seva_areas: string;
  seva_sub_areas: string;
}

export interface SevadarAttendanceReportSummary {
  sevadar_count: number;
  total_attendance_days: number;
  date_from: string | null;
  date_to: string | null;
  year: number | null;
  quarter: number | null;
  weekday: number | null;
  weekend: boolean | null;
  seva_area_id: string | null;
}

export interface SevadarAttendanceReportResponse {
  rows: SevadarAttendanceReportRow[];
  summary: SevadarAttendanceReportSummary;
}

export interface AttendanceReportFilters {
  centreId: string | null;
  allCentres?: boolean;
  search?: string | null;
  dateFrom?: string | null;
  dateTo?: string | null;
  year?: number | null;
  quarter?: number | null;
  weekday?: number | null;
  weekend?: boolean | null;
  sevaAreaId?: string | null;
  limit?: number;
}

function filterParams(p: AttendanceReportFilters) {
  return {
    ...(p.centreId ? { centre_id: p.centreId } : {}),
    ...(p.search?.trim() ? { search: p.search.trim() } : {}),
    ...(p.dateFrom ? { date_from: p.dateFrom } : {}),
    ...(p.dateTo ? { date_to: p.dateTo } : {}),
    ...(p.year != null ? { year: p.year } : {}),
    ...(p.quarter != null ? { quarter: p.quarter } : {}),
    ...(p.weekday != null ? { weekday: p.weekday } : {}),
    ...(p.weekend != null ? { weekend: p.weekend } : {}),
    ...(p.sevaAreaId ? { seva_area_id: p.sevaAreaId } : {}),
    limit: p.limit ?? 2000,
  };
}

export function useSevadarAttendanceReport(
  p: AttendanceReportFilters,
  enabled = true,
) {
  return useQuery({
    queryKey: queryKeys.attendanceReport(
      p.centreId,
      p.search ?? "",
      p.dateFrom ?? "",
      p.dateTo ?? "",
      p.year ?? "",
      p.quarter ?? "",
      p.weekday ?? "",
      p.weekend ?? "",
      p.sevaAreaId ?? "",
      p.limit ?? 2000,
    ),
    enabled: enabled && centreScopeEnabled(p.centreId, p.allCentres ?? false),
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<SevadarAttendanceReportResponse>(
        "/api/v1/reports/attendance",
        { params: filterParams(p) },
      );
      return data;
    },
  });
}

export async function downloadSevadarAttendanceCsv(
  p: AttendanceReportFilters,
): Promise<void> {
  await withTotpStepUp(async () => {
    const res = await api.get("/api/v1/reports/attendance/export", {
      params: filterParams(p),
      responseType: "blob",
    });
    const cd: string = res.headers["content-disposition"] ?? "";
    const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
    const filename =
      (match && decodeURIComponent(match[1])) ||
      "sevadar_attendance_report.csv";
    const url = window.URL.createObjectURL(res.data as Blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  });
}
