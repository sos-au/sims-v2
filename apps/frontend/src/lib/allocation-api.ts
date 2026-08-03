"use client";

/**
 * Allocation-gap report + seva demand entry (Decision 029 / Plan 25 Package 3).
 * Report read and demand write stay separate; CSV export is gated on
 * reports.allocation.export (never implied by read alone).
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";

export interface AllocationReportRow {
  event_id: string;
  event_name: string;
  centre_id: string;
  seva_area_id: string;
  seva_area_name: string;
  category_id: string | null;
  category_name: string | null;
  area_id: string | null;
  area_name: string | null;
  required_count: number;
  allocated: number;
  variance: number;
  status: string;
}

export interface AllocationReportSummary {
  required_count: number;
  allocated: number;
  variance: number;
  status: string;
  row_count: number;
}

export interface AllocationReportResponse {
  rows: AllocationReportRow[];
  summary: AllocationReportSummary;
}

export interface AllocationFilters {
  centreId: string | null;
  eventId?: string | null;
  categoryId?: string | null;
  areaId?: string | null;
  subAreaId?: string | null;
}

export interface SevaDemandRow {
  id: string;
  event_id: string;
  seva_area_id: string;
  required_count: number;
  notes: string | null;
  centre_id: string;
}

export interface SevaDemandCreate {
  event_id: string;
  seva_area_id: string;
  required_count: number;
  notes?: string | null;
}

export interface SevaDemandUpdate {
  required_count?: number;
  notes?: string | null;
}

export interface ReportEvent {
  id: string;
  centre_id: string;
  event_type_id: string;
  name: string;
  is_active: boolean;
}

function filterParams(p: AllocationFilters) {
  return {
    ...(p.centreId ? { centre_id: p.centreId } : {}),
    ...(p.eventId ? { event_id: p.eventId } : {}),
    ...(p.categoryId ? { category_id: p.categoryId } : {}),
    ...(p.areaId ? { area_id: p.areaId } : {}),
    ...(p.subAreaId ? { sub_area_id: p.subAreaId } : {}),
  };
}

export function useAllocationReport(p: AllocationFilters, enabled = true) {
  return useQuery({
    queryKey: [
      "allocation-report",
      p.centreId,
      p.eventId ?? "",
      p.categoryId ?? "",
      p.areaId ?? "",
      p.subAreaId ?? "",
    ],
    enabled: enabled && !!p.centreId,
    placeholderData: (prev) => prev,
    queryFn: async () => {
      const { data } = await api.get<AllocationReportResponse>(
        "/api/v1/reports/allocation",
        { params: filterParams(p) },
      );
      return data;
    },
  });
}

export async function downloadAllocationCsv(
  p: AllocationFilters,
): Promise<void> {
  const res = await api.get("/api/v1/reports/allocation/export", {
    params: filterParams(p),
    responseType: "blob",
  });
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename =
    (match && decodeURIComponent(match[1])) || "allocation_report.csv";
  const url = window.URL.createObjectURL(res.data as Blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

export function useReportEvents(centreId: string | null) {
  return useQuery({
    queryKey: ["allocation-events", centreId],
    enabled: !!centreId,
    queryFn: async () => {
      const { data } = await api.get<ReportEvent[]>("/api/v1/events", {
        params: { centre_id: centreId },
      });
      return data;
    },
  });
}

export function useSevaDemandList(centreId: string | null) {
  return useQuery({
    queryKey: ["seva-demand", centreId],
    enabled: !!centreId,
    queryFn: async () => {
      const { data } = await api.get<SevaDemandRow[]>("/api/v1/seva-demand", {
        params: { centre_id: centreId },
      });
      return data;
    },
  });
}

export function useCreateSevaDemand(centreId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: SevaDemandCreate) => {
      const { data } = await api.post<SevaDemandRow>(
        "/api/v1/seva-demand",
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["seva-demand", centreId] });
      qc.invalidateQueries({ queryKey: ["allocation-report"] });
    },
  });
}

export function useUpdateSevaDemand(centreId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      demandId,
      body,
    }: {
      demandId: string;
      body: SevaDemandUpdate;
    }) => {
      const { data } = await api.patch<SevaDemandRow>(
        `/api/v1/seva-demand/${demandId}`,
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["seva-demand", centreId] });
      qc.invalidateQueries({ queryKey: ["allocation-report"] });
    },
  });
}

export function useSoftDeleteSevaDemand(centreId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (demandId: string) => {
      await api.delete(`/api/v1/seva-demand/${demandId}`);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["seva-demand", centreId] });
      qc.invalidateQueries({ queryKey: ["allocation-report"] });
    },
  });
}
