"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { queryKeys } from "@/lib/query-keys";
import type { TourHost } from "@/lib/tour-allocation";
import type {
  AllocationGuest,
  GuestMatchOption,
  GuestPage,
} from "@/lib/api-types";
export type { AllocationGuest, GuestMatchOption } from "@/lib/api-types";

export type GuestStatus = "unmatched" | "matched";
const route = (host: TourHost) => `/api/v1/tour-eoi/allocation/${host}/guests`;
export const guestPageSize = 20;
/** Load the review revision for just the guest the planner opened. */
export function useAllocationGuest(host: TourHost, id: string) {
  return useQuery({
    queryKey: [...queryKeys.tourEoi.all, "allocation", host, "guest", id],
    staleTime: 0,
    gcTime: 0,
    queryFn: async ({ signal }) =>
      (
        await api.get<AllocationGuest>(
          route(host) + "/" + encodeURIComponent(id),
          {
            signal,
          },
        )
      ).data,
  });
}
export function useAllocationGuests(
  host: TourHost,
  status: GuestStatus,
  page: number,
) {
  return useQuery({
    queryKey: [
      ...queryKeys.tourEoi.all,
      "allocation",
      host,
      "guests",
      status,
      page,
    ],
    queryFn: async ({ signal }) =>
      (
        await api.get<GuestPage>(route(host), {
          params: {
            status,
            offset: page * guestPageSize,
            limit: guestPageSize,
          },
          signal,
        })
      ).data,
  });
}
export function useGuestMatchOptions(
  host: TourHost,
  id: string,
  search: string,
) {
  return useQuery({
    queryKey: [
      ...queryKeys.tourEoi.all,
      "allocation",
      host,
      "people",
      id,
      search,
    ],
    enabled: search.length >= 2,
    queryFn: async ({ signal }) =>
      (
        await api.get<GuestMatchOption[]>(
          route(host) + "/" + encodeURIComponent(id) + "/people",
          { params: { search }, signal },
        )
      ).data,
  });
}
export function useMatchAllocationGuest(host: TourHost) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      guest,
      sevadarId,
    }: {
      guest: AllocationGuest;
      sevadarId: string | null;
    }) => {
      await api.put(
        route(host) + "/" + encodeURIComponent(guest.id) + "/match",
        { sevadar_id: sevadarId, revision: guest.revision },
      );
    },
    onSettled: () =>
      qc.invalidateQueries({
        queryKey: [...queryKeys.tourEoi.all, "allocation", host],
      }),
  });
}
