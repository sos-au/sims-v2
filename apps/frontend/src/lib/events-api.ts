"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  EventCreate,
  EventRead,
  EventUpdate,
  EventTypeOption,
} from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { centreScopeEnabled, centreScopeParams } from "@/lib/centre-scope";
import { queryKeys } from "@/lib/query-keys";

export type EventRecord = EventRead;

export function useEvents(
  centreId: string | null,
  includeInactive = false,
  enabled = true,
  offset = 0,
  limit = 50,
  allCentres = false,
) {
  return useQuery({
    queryKey: queryKeys.events.list(centreId, includeInactive, offset, limit),
    enabled: enabled && centreScopeEnabled(centreId, allCentres),
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<EventRecord[]>("/api/v1/events", {
        params: {
          ...centreScopeParams(centreId),
          include_inactive: includeInactive,
          offset,
          limit,
        },
      });
      return data;
    },
  });
}

export function useEventTypesAdmin(enabled = true) {
  return useQuery({
    queryKey: [...queryKeys.areas.eventTypes, "admin"],
    enabled,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<EventTypeAdmin[]>(
        "/api/v1/events/event-types",
        {
          params: { include_inactive: true },
        },
      );
      return data;
    },
  });
}

type EventTypeAdmin = EventTypeOption & { is_active: boolean };

export function useCreateEventType() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: { name: string }) => {
      const { data } = await api.post<EventTypeAdmin>(
        "/api/v1/events/event-types",
        body,
      );
      return data;
    },
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: queryKeys.areas.eventTypes }),
  });
}

export function useUpdateEventType() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      eventTypeId,
      body,
    }: {
      eventTypeId: string;
      body: { name?: string; is_active?: boolean };
    }) => {
      const { data } = await api.patch<EventTypeAdmin>(
        `/api/v1/events/event-types/${eventTypeId}`,
        body,
      );
      return data;
    },
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: queryKeys.areas.eventTypes }),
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
  // Prefix match covers active-only and include_inactive variants.
  queryClient.invalidateQueries({
    queryKey: ["allocation-events", centreId],
  });
  queryClient.invalidateQueries({ queryKey: queryKeys.allocation.reportAll });
}
