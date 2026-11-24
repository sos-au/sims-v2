"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  TourAllocationCreate,
  TourAllocationBulkCreate,
  TourAllocationUpdate,
  TourAllocationSetup,
  TourAllocationStarted,
  TourAllocationWorkspace,
} from "@/lib/api-types";
import type { TourHost } from "@/lib/tour-allocation";
import { queryKeys } from "@/lib/query-keys";

export function useStartedTourAllocations() {
  return useQuery({
    queryKey: queryKeys.tourEoi.startedAllocations,
    queryFn: async ({ signal }) =>
      (
        await api.get<TourAllocationStarted[]>(
          "/api/v1/tour-eoi/allocation/started",
          { signal },
        )
      ).data,
  });
}

export function useTourAllocationSetup(host: TourHost | "") {
  return useQuery({
    queryKey: [...queryKeys.tourEoi.all, "allocation-setup", host],
    enabled: !!host,
    queryFn: async ({ signal }) =>
      (
        await api.get<TourAllocationSetup>(
          `/api/v1/tour-eoi/allocation/${host}/setup`,
          { signal },
        )
      ).data,
  });
}

export function useTourAllocation(host: TourHost, eventId: string) {
  return useQuery({
    queryKey: [...queryKeys.tourEoi.all, "allocation", host, eventId],
    // Do not retain a previous host's candidates while loading a new host.
    queryFn: async ({ signal }) =>
      (
        await api.get<TourAllocationWorkspace>(
          `/api/v1/tour-eoi/allocation/${host}`,
          { params: eventId ? { event_id: eventId } : {}, signal },
        )
      ).data,
  });
}

export type AllocationChange =
  | { action: "create"; body: TourAllocationCreate }
  | { action: "bulk"; body: TourAllocationBulkCreate }
  | { action: "update"; id: string; body: TourAllocationUpdate }
  | { action: "delete"; id: string; version: number };

export function useChangeTourAllocation(host: TourHost, eventId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (change: AllocationChange) => {
      const base = `/api/v1/tour-eoi/allocation/${host}/${encodeURIComponent(eventId)}/assignments`;
      switch (change.action) {
        case "create":
          await api.post(base, change.body);
          break;
        case "bulk":
          await api.post(base + "/bulk", change.body);
          break;
        case "update":
          await api.put(
            base + "/" + encodeURIComponent(change.id),
            change.body,
          );
          break;
        case "delete":
          await api.delete(base + "/" + encodeURIComponent(change.id), {
            params: { version: change.version },
          });
          break;
      }
    },
    // The roster may also have changed on another planner's screen. Re-read on
    // conflicts and unknown outcomes; never optimistically claim the places.
    onSettled: () =>
      Promise.all([
        qc.invalidateQueries({
          queryKey: [...queryKeys.tourEoi.all, "allocation", host],
        }),
        qc.invalidateQueries({
          queryKey: queryKeys.tourEoi.startedAllocations,
        }),
        // The demand table and its filtered reports read these placements too.
        qc.invalidateQueries({ queryKey: queryKeys.allocation.reportAll }),
      ]),
  });
}
