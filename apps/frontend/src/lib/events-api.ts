"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type { EventCreate, EventRead, EventUpdate } from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

export type EventRecord = EventRead;

export function useEvents(
  centreId: string | null,
  includeInactive = false,
  enabled = true,
  offset = 0,
  limit = 50,
) {
  return useQuery({
    queryKey: queryKeys.events.list(centreId, includeInactive, offset, limit),
    enabled: enabled && !!centreId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<EventRecord[]>("/api/v1/events", {
        params: {
          centre_id: centreId,
          include_inactive: includeInactive,
          offset,
          limit,
        },
      });
      return data;
    },
  });
}

export function useCreateEvent(centreId: string | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: EventCreate) => {
      const { data } = await api.post<EventRecord>("/api/v1/events", body);
      return data;
    },
    onSuccess: () => invalidateEventQueries(queryClient, centreId),
  });
}

export function useUpdateEvent(centreId: string | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      eventId,
      body,
    }: {
      eventId: string;
      body: EventUpdate;
    }) => {
      const { data } = await api.patch<EventRecord>(
        `/api/v1/events/${eventId}`,
        body,
      );
      return data;
    },
    onSuccess: () => invalidateEventQueries(queryClient, centreId),
  });
}

function invalidateEventQueries(
  queryClient: ReturnType<typeof useQueryClient>,
  centreId: string | null,
) {
  queryClient.invalidateQueries({ queryKey: queryKeys.events.all });
  queryClient.invalidateQueries({
    queryKey: queryKeys.allocation.reportEvents(centreId),
  });
  queryClient.invalidateQueries({ queryKey: queryKeys.allocation.reportAll });
  queryClient.invalidateQueries({ queryKey: queryKeys.sangatEvents(centreId) });
}
