"use client";

/**
 * Allocation-gap report + seva demand entry (Decision 029 / Plan 25 Package 3).
 * Report read and demand write stay separate; CSV export is gated on
 * reports.allocation.export (never implied by read alone).
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  AllocationDemandPeopleResponse,
  CurrentUser,
  AllocationReportResponse,
  ReportEvent,
  SevaDemandCreate,
  SevaDemandRow,
  SevaDemandUpdate,
} from "@/lib/api-types";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { centreScopeEnabled, centreScopeParams } from "@/lib/centre-scope";
import { queryKeys } from "@/lib/query-keys";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { isNationalTourPlanner } from "@/lib/tour-allocation";

export type {
  AllocationReportResponse,
  AllocationReportRow,
} from "@/lib/api-types";
export type {
  SevaDemandCreate,
  SevaDemandRow,
  SevaDemandUpdate,
} from "@/lib/api-types";

export function useAllocationDemandPeople(demandId: string, basis: string) {
  const { user } = useCurrentUser();
  return useQuery({
    // Names are permission-scoped and are not kept after the row closes.
    queryKey: [
      ...queryKeys.allocation.reportAll,
      "people",
      demandId,
      basis,
      user?.id,
      user?.is_national,
      user?.national_permissions,
      user?.permissions_by_centre,
      user?.roles,
    ],
    enabled: !!user,
    staleTime: 0,
    gcTime: 0,
    retry: false,
    queryFn: async ({ signal }) =>
      (
        await api.get<AllocationDemandPeopleResponse>(
          `/api/v1/reports/allocation/demands/${encodeURIComponent(demandId)}/people`,
          { signal },
        )
      ).data,
  });
}

export interface AllocationFilters {
  centreId: string | null;
  allCentres?: boolean;
  eventId?: string | null;
  categoryId?: string | null;
  areaId?: string | null;
  subAreaId?: string | null;
  limit?: number;
}

function filterParams(p: AllocationFilters) {
  return {
    ...(p.centreId ? { centre_id: p.centreId } : {}),
    ...(p.eventId ? { event_id: p.eventId } : {}),
    ...(p.categoryId ? { category_id: p.categoryId } : {}),
    ...(p.areaId ? { area_id: p.areaId } : {}),
    ...(p.subAreaId ? { sub_area_id: p.subAreaId } : {}),
    limit: p.limit ?? 1000,
  };
}

function permissionScope(user: CurrentUser, permission: string) {
  return user.national_permissions.includes(permission)
    ? "national"
    : Object.keys(user.permissions_by_centre)
        .filter((id) => user.permissions_by_centre[id].includes(permission))
        .sort();
}

export function useAllocationReport(p: AllocationFilters, enabled = true) {
  const { user } = useCurrentUser();
  // Responses are permission-dependent, even with identical event filters.
  // Never reuse a planner's counts or a previous reader's centre scope.
  const view = user && {
    userId: user.id,
    tourPlanner: isNationalTourPlanner(user),
    readScope: permissionScope(user, "reports.allocation.read"),
    peopleScope: permissionScope(user, "sevadar.read"),
  };
  return useQuery({
    queryKey: queryKeys.allocation.report(
      p.centreId,
      p.eventId ?? "",
      p.categoryId ?? "",
      p.areaId ?? "",
      p.subAreaId ?? "",
      p.limit ?? 1000,
      view,
    ),
    enabled:
      !!user &&
      enabled &&
      centreScopeEnabled(p.centreId, p.allCentres ?? false),
    staleTime: CACHE_POLICY.operational,
    queryFn: async ({ signal }) => {
      const { data } = await api.get<AllocationReportResponse>(
        "/api/v1/reports/allocation",
        { params: filterParams(p), signal },
      );
      return data;
    },
  });
}

export async function downloadAllocationCsv(
  p: AllocationFilters,
): Promise<void> {
  await withTotpStepUp(async () => {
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
  });
}

export function useReportEvents(
  centreId: string | null,
  allCentres = false,
  includeInactive = false,
) {
  return useQuery({
    queryKey: queryKeys.allocation.reportEvents(centreId, includeInactive),
    enabled: centreScopeEnabled(centreId, allCentres),
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<ReportEvent[]>("/api/v1/events", {
        params: {
          ...centreScopeParams(centreId),
          include_inactive: includeInactive,
          limit: 500,
        },
      });
      return data;
    },
  });
}

export function useSevaDemandList(centreId: string | null, allCentres = false) {
  return useQuery({
    queryKey: queryKeys.allocation.demand(centreId),
    enabled: centreScopeEnabled(centreId, allCentres),
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<SevaDemandRow[]>("/api/v1/seva-demand", {
        params: { ...centreScopeParams(centreId), limit: 500 },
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
      qc.invalidateQueries({ queryKey: queryKeys.allocation.demand(centreId) });
      qc.invalidateQueries({ queryKey: queryKeys.allocation.reportAll });
      qc.invalidateQueries({ queryKey: queryKeys.tourEoi.startedAllocations });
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
      qc.invalidateQueries({ queryKey: queryKeys.allocation.demand(centreId) });
      qc.invalidateQueries({ queryKey: queryKeys.allocation.reportAll });
      qc.invalidateQueries({ queryKey: queryKeys.tourEoi.startedAllocations });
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
      qc.invalidateQueries({ queryKey: queryKeys.allocation.demand(centreId) });
      qc.invalidateQueries({ queryKey: queryKeys.allocation.reportAll });
      qc.invalidateQueries({ queryKey: queryKeys.tourEoi.startedAllocations });
    },
  });
}
