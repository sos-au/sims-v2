"use client";

import {
  useMutation,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import api from "@/lib/api";
import type { Centre, CentreCreate, CentreUpdate } from "@/lib/api-types";
import { queryKeys } from "@/lib/query-keys";

function invalidateCentres(queryClient: QueryClient) {
  return Promise.all([
    queryClient.invalidateQueries({ queryKey: queryKeys.centres }),
    queryClient.invalidateQueries({ queryKey: queryKeys.areas.all }),
    queryClient.invalidateQueries({ queryKey: queryKeys.currentUser }),
  ]);
}

export function useCreateCentre() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: CentreCreate) => {
      const { data } = await api.post<Centre>("/api/v1/centres", body);
      return data;
    },
    onSuccess: () => invalidateCentres(queryClient),
  });
}

export function useUpdateCentre() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      centreId,
      body,
    }: {
      centreId: string;
      body: CentreUpdate;
    }) => {
      const { data } = await api.patch<Centre>(
        `/api/v1/centres/${centreId}`,
        body,
      );
      return data;
    },
    onSuccess: () => invalidateCentres(queryClient),
  });
}

export function useDeactivateCentre() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      centreId,
      reason,
    }: {
      centreId: string;
      reason: string;
    }) => {
      const { data } = await api.post<Centre>(
        `/api/v1/centres/${centreId}/deactivate`,
        { reason },
      );
      return data;
    },
    onSuccess: () => invalidateCentres(queryClient),
  });
}
