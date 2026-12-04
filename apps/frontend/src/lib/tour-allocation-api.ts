"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  TourAllocationCreate,
  TourAllocationBulkCreate,
  TourAllocationBulkRemove,
  TourAllocationUpdate,
  TourAllocationSetup,
  TourAllocationStarted,
  TourAllocationWorkspace,
  TourContactImportResult,
  TourContactMatchConfirm,
  TourContactMatchPreview,
  TourContactMatchResult,
} from "@/lib/api-types";
import type { TourHost } from "@/lib/tour-allocation";
import { queryKeys } from "@/lib/query-keys";

export function useTourHosts(accessKey: string) {
  return useQuery({
    queryKey: [...queryKeys.tourEoi.all, "allocation-hosts", accessKey],
    queryFn: async ({ signal }) =>
      (
        await api.get<TourHost[]>("/api/v1/tour-eoi/allocation/hosts", {
          signal,
        })
      ).data,
  });
}

export function useStartedTourAllocations(accessKey = "") {
  return useQuery({
    queryKey: [...queryKeys.tourEoi.startedAllocations, accessKey],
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

export type AllocationAttendanceWindow =
  | { period: "12m" | "6m" | "1m" }
  | { period: "custom"; from: string; to: string };

export const defaultAllocationAttendanceWindow: AllocationAttendanceWindow = {
  period: "12m",
};

export function useTourAllocation(
  host: TourHost,
  eventId: string,
  accessKey = "",
  attendance: AllocationAttendanceWindow = defaultAllocationAttendanceWindow,
) {
  const scope = [
    ...queryKeys.tourEoi.all,
    "allocation",
    host,
    eventId,
    accessKey,
  ];
  return useQuery<TourAllocationWorkspace>({
    queryKey: [...scope, attendance],
    // Keep the filter panel mounted while changing periods, never across access scopes.
    placeholderData: (previous, query) =>
      scope.every((part, i) => query?.queryKey[i] === part)
        ? previous
        : undefined,
    queryFn: async ({ signal }) =>
      (
        await api.get<TourAllocationWorkspace>(
          `/api/v1/tour-eoi/allocation/${host}`,
          {
            params: {
              ...(eventId && { event_id: eventId }),
              ...(attendance.period !== "12m" && {
                attendance_period: attendance.period,
              }),
              ...(attendance.period === "custom" && {
                attendance_from: attendance.from,
                attendance_to: attendance.to,
              }),
            },
            signal,
          },
        )
      ).data,
  });
}

export function useUploadTourContacts(host: TourHost) {
  const qc = useQueryClient();
  return useMutation({
    gcTime: 0,
    mutationFn: async ({
      location,
      file,
    }: {
      location: string;
      file: File;
    }) => {
      const body = new FormData();
      body.append("location", location);
      body.append("file", file);
      const { data } = await api.post<TourContactImportResult>(
        `/api/v1/tour-eoi/allocation/${host}/contacts/upload`,
        body,
        {
          headers: { "Content-Type": "multipart/form-data" },
          timeout: 120_000,
        },
      );
      return data;
    },
    onSuccess: () =>
      qc.invalidateQueries({
        queryKey: [...queryKeys.tourEoi.all, "allocation", host],
      }),
  });
}

export function useTourContactMatches(host: TourHost, location: string) {
  return useQuery({
    queryKey: [
      ...queryKeys.tourEoi.all,
      "allocation",
      host,
      "contact-matches",
      location,
    ],
    // Contact review is opt-in. Do not retain names, phone numbers or review
    // tokens once the planner leaves this review.
    gcTime: 0,
    staleTime: 0,
    queryFn: async ({ signal }) =>
      (
        await api.get<TourContactMatchPreview>(
          `/api/v1/tour-eoi/allocation/${host}/contacts/matches`,
          { params: { location }, signal },
        )
      ).data,
  });
}

export function useConfirmTourContactMatches(host: TourHost) {
  const qc = useQueryClient();
  return useMutation({
    gcTime: 0,
    retry: false,
    mutationFn: async (body: TourContactMatchConfirm) =>
      (
        await api.post<TourContactMatchResult>(
          `/api/v1/tour-eoi/allocation/${host}/contacts/matches/confirm`,
          body,
        )
      ).data,
    // Re-read every affected event roster and this preview, including after a
    // conflict or an unknown outcome. Never optimistically link a person.
    onSettled: () =>
      qc.invalidateQueries({
        queryKey: [...queryKeys.tourEoi.all, "allocation", host],
      }),
  });
}

export type AllocationChange =
  | { action: "create"; body: TourAllocationCreate }
  | { action: "bulk"; body: TourAllocationBulkCreate }
  | { action: "bulk-delete"; body: TourAllocationBulkRemove }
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
        case "bulk-delete":
          await api.post(base + "/bulk-remove", change.body);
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
