"use client";

/**
 * Seva Report API (Spec 10 RPT-04) — assignment rows with dynamic cert columns.
 */
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import type { SevaRole } from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { centreScopeEnabled } from "@/lib/centre-scope";
import { queryKeys } from "@/lib/query-keys";

export interface SevaReportCertificateCell {
  id_number: string | null;
  expiry_date: string | null;
}

export interface SevaReportRow {
  serial_no: number;
  seva_id: string;
  sevadar_id: string;
  sangat_id: string;
  centre_id: string;
  centre_name: string;
  title: string | null;
  first_name: string | null;
  last_name: string | null;
  suburb: string | null;
  category_id: string | null;
  category_name: string;
  area_id: string | null;
  area_name: string;
  sub_area_id: string | null;
  team_name: string;
  role: string;
  in_seva_since: string;
  start_date: string | null;
  mobile: string | null;
  email: string | null;
  certificates: Record<string, SevaReportCertificateCell>;
}

export interface SevaReportSummary {
  row_count: number;
  total_count: number;
  truncated: boolean;
  centre_id: string | null;
  category_id: string | null;
  area_id: string | null;
  sub_area_id: string | null;
  role: string | null;
  event_id: string | null;
}

export interface SevaReportResponse {
  rows: SevaReportRow[];
  certificate_columns: string[];
  summary: SevaReportSummary;
}

export interface SevaReportFilters {
  centreId: string | null;
  allCentres?: boolean;
  categoryId?: string | null;
  areaId?: string | null;
  subAreaId?: string | null;
  role?: SevaRole | null;
  eventId?: string | null;
  limit?: number;
}

function filterParams(p: SevaReportFilters) {
  return {
    ...(p.centreId ? { centre_id: p.centreId } : {}),
    ...(p.categoryId ? { category_id: p.categoryId } : {}),
    ...(p.areaId ? { area_id: p.areaId } : {}),
    ...(p.subAreaId ? { sub_area_id: p.subAreaId } : {}),
    ...(p.role ? { role: p.role } : {}),
    ...(p.eventId ? { event_id: p.eventId } : {}),
    limit: p.limit ?? 2000,
  };
}

export function useSevaReport(p: SevaReportFilters, enabled = true) {
  return useQuery({
    queryKey: queryKeys.sevaReport(
      p.centreId,
      p.categoryId ?? "",
      p.areaId ?? "",
      p.subAreaId ?? "",
      p.role ?? "",
      p.eventId ?? "",
      p.limit ?? 2000,
    ),
    enabled: enabled && centreScopeEnabled(p.centreId, p.allCentres ?? false),
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<SevaReportResponse>(
        "/api/v1/reports/seva",
        {
          params: filterParams(p),
        },
      );
      return data;
    },
  });
}

export async function downloadSevaReportCsv(
  p: SevaReportFilters,
): Promise<void> {
  await withTotpStepUp(async () => {
    const res = await api.get("/api/v1/reports/seva/export", {
      params: filterParams(p),
      responseType: "blob",
    });
    const cd: string = res.headers["content-disposition"] ?? "";
    const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
    const filename =
      (match && decodeURIComponent(match[1])) || "seva_report.csv";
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
