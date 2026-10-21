"use client";

/**
 * Seva Assignments changelist data layer (legacy Seva admin equivalent).
 *  - GET   /seva                 -> paged assignment rows across sevadars
 *  - POST  /sevadars/{id}/seva   -> create one assignment (bulk = loop)
 *  - PATCH /seva/{id}            -> edit / finish one assignment (bulk = loop)
 */
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { getApiErrorDetail } from "@/lib/api-error";
import { centreScopeEnabled, centreScopeParams } from "@/lib/centre-scope";
import { CACHE_POLICY } from "@/lib/cache-policy";
import type { SevaAssignmentListResponse, SevaCreate } from "@/lib/api-types";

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

export type BulkOutcome = {
  id: string;
  ok: boolean;
  error?: string;
};

async function runBulk(
  ids: string[],
  fn: (id: string) => Promise<unknown>,
): Promise<BulkOutcome[]> {
  const outcomes: BulkOutcome[] = [];
  for (const id of ids) {
    try {
      await fn(id);
      outcomes.push({ id, ok: true });
    } catch (error) {
      const detail = getApiErrorDetail(error);
      outcomes.push({
        id,
        ok: false,
        error: typeof detail === "string" ? detail : "Request failed",
      });
    }
  }
  return outcomes;
}

/** Assign the same seva (event + area + role) to many sevadars, one POST each. */
export function bulkAssignSeva(
  sevadarIds: string[],
  body: SevaCreate,
): Promise<BulkOutcome[]> {
  return runBulk(sevadarIds, (sevadarId) =>
    api.post(`/api/v1/sevadars/${sevadarId}/seva`, body),
  );
}

/** Finish (close) many active assignments with a shared end date. */
export function bulkFinishSeva(
  sevaIds: string[],
  endDate: string,
): Promise<BulkOutcome[]> {
  return runBulk(sevaIds, (sevaId) =>
    api.patch(`/api/v1/seva/${sevaId}`, {
      status: "CLOSED",
      end_date: endDate,
    }),
  );
}
