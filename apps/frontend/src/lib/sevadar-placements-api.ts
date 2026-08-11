"use client";

/**
 * Sevadar operational placements (Plan 07) — list / create / end.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

export type PlacementStatus = "ACTIVE" | "ENDED";

export type PlacementRecord = {
  id: string;
  sevadar_id: string;
  centre_id: string;
  centre_name?: string | null;
  status: PlacementStatus;
  valid_from: string;
  valid_to?: string | null;
  reason?: string | null;
};

export type PlacementListResponse = {
  items: PlacementRecord[];
};

export type PlacementCreate = {
  centre_id: string;
  valid_from?: string | null;
  reason?: string | null;
};

export type PlacementCentreOption = {
  id: string;
  name: string;
};

export function useEligiblePlacementCentres(
  sevadarId: string | undefined,
  enabled = true,
) {
  return useQuery({
    queryKey: queryKeys.sevadarPlacementEligibleCentres(sevadarId ?? ""),
    enabled: !!sevadarId && enabled,
    staleTime: CACHE_POLICY.reference,
    queryFn: async () => {
      const { data } = await api.get<PlacementCentreOption[]>(
        `/api/v1/sevadars/${sevadarId}/placements/eligible-centres`,
      );
      return data;
    },
  });
}

export function useSevadarPlacements(sevadarId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.sevadarPlacements(sevadarId ?? ""),
    enabled: !!sevadarId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<PlacementListResponse>(
        `/api/v1/sevadars/${sevadarId}/placements`,
      );
      return data;
    },
  });
}

export function useCreateSevadarPlacement(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: PlacementCreate) => {
      const { data } = await api.post<PlacementRecord>(
        `/api/v1/sevadars/${sevadarId}/placements`,
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: queryKeys.sevadarPlacements(sevadarId),
      });
    },
  });
}

export function useEndSevadarPlacement(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (placementId: string) => {
      const { data } = await api.post<PlacementRecord>(
        `/api/v1/sevadars/${sevadarId}/placements/${placementId}/end`,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: queryKeys.sevadarPlacements(sevadarId),
      });
    },
  });
}
