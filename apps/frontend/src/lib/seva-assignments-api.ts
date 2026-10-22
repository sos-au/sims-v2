"use client";

/**
 * Seva Assignments changelist data layer (legacy Seva admin equivalent).
 *  - GET   /seva                 -> paged assignment rows across sevadars
 *  - POST  /seva/bulk-assign     -> assign one seva to many sevadars (atomic)
 *  - POST  /seva/bulk-finish     -> finish many assignments (atomic)
 */
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { centreScopeEnabled, centreScopeParams } from "@/lib/centre-scope";
import { CACHE_POLICY } from "@/lib/cache-policy";
import type {
  SevaAssignmentListResponse,
  SevaCreate,
  SevaRecord,
} from "@/lib/api-types";

export const SEVA_ASSIGNMENTS_KEY = "seva-assignments" as const;

export type SevaAssignmentFilters = {
  centreId: string | null;
  allCentres?: boolean;
  category?: string | null;
  status?: string | null;
  role?: string | null;
  sevaAreaId?: string | null;
  eventId?: string | null;
  search?: string | null;
  offset?: number;
  limit?: number;
};

export function useSevaAssignments(
  filters: SevaAssignmentFilters,
  enabled = true,
) {
  const offset = filters.offset ?? 0;
  const limit = filters.limit ?? 50;
  return useQuery({
    queryKey: [
      SEVA_ASSIGNMENTS_KEY,
      filters.centreId,
      filters.allCentres ?? false,
      filters.category ?? "",
      filters.status ?? "",
      filters.role ?? "",
      filters.sevaAreaId ?? "",
      filters.eventId ?? "",
      filters.search ?? "",
      offset,
      limit,
    ],
    enabled:
      enabled && centreScopeEnabled(filters.centreId, filters.allCentres),
    staleTime: CACHE_POLICY.operational,
    placeholderData: (prev) => prev,
    queryFn: async () => {
      const { data } = await api.get<SevaAssignmentListResponse>(
        "/api/v1/seva",
        {
          params: {
            ...centreScopeParams(filters.centreId),
            ...(filters.category && filters.category !== "All"
              ? { category: filters.category }
              : {}),
            ...(filters.status ? { status: filters.status } : {}),
            ...(filters.role ? { role: filters.role } : {}),
            ...(filters.sevaAreaId ? { seva_area_id: filters.sevaAreaId } : {}),
            ...(filters.eventId ? { event_id: filters.eventId } : {}),
            ...(filters.search ? { search: filters.search } : {}),
            offset,
            limit,
          },
        },
      );
      return data;
    },
  });
}

/**
 * Assign the same seva (event + area + role) to many sevadars in ONE atomic
 * request — either every sevadar is assigned or none is (legacy semantics).
 * Rejects with the API error (detail names the offending sevadar) on failure.
 */
export async function bulkAssignSeva(
  sevadarIds: string[],
  body: SevaCreate,
): Promise<SevaRecord[]> {
  const { data } = await api.post<SevaRecord[]>("/api/v1/seva/bulk-assign", {
    sevadar_ids: sevadarIds,
    ...body,
  });
  return data;
}

/**
 * Finish (close) many active assignments with a shared end date in ONE
 * atomic request — all closed or none. Rejects on failure.
 */
export async function bulkFinishSeva(
  sevaIds: string[],
  endDate: string,
): Promise<SevaRecord[]> {
  const { data } = await api.post<SevaRecord[]>("/api/v1/seva/bulk-finish", {
    seva_ids: sevaIds,
    end_date: endDate,
  });
  return data;
}
