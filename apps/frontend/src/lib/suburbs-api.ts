"use client";

/** Suburb reference data and global suburb catalogue administration. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type { AustralianState, SuburbOption } from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

export type ManagedSuburb = SuburbOption & { id: string };

export type SuburbCreateInput = {
  name: string;
  state: AustralianState;
  postcode?: string | null;
};

export type SuburbUpdateInput = {
  name?: string;
  postcode?: string | null;
};

/** All suburbs for a state (VIC / NSW / …). Cached aggressively — reference data. */
export function useSuburbs(state: string | null | undefined) {
  return useQuery({
    queryKey: queryKeys.suburbs(state ?? ""),
    enabled: !!state,
    staleTime: CACHE_POLICY.longReference,
    queryFn: async () => {
      const { data } = await api.get<SuburbOption[]>("/api/v1/suburbs", {
        params: { state },
      });
      return data;
    },
  });
}

/** All canonical suburbs, optionally filtered by state, for administrators. */
export function useManagedSuburbs(state?: AustralianState | "") {
  return useQuery({
    queryKey: queryKeys.suburbsManage(state ?? ""),
    staleTime: CACHE_POLICY.reference,
    queryFn: async () => {
      const { data } = await api.get<ManagedSuburb[]>(
        "/api/v1/suburbs/manage",
        {
          params: state ? { state } : undefined,
        },
      );
      return data;
    },
  });
}

export function useCreateSuburb() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: SuburbCreateInput) => {
      const { data } = await api.post<ManagedSuburb>("/api/v1/suburbs", body);
      return data;
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.suburbsManageAll });
      void qc.invalidateQueries({ queryKey: ["suburbs"] });
    },
  });
}

export function useUpdateSuburb(suburbId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: SuburbUpdateInput) => {
      const { data } = await api.patch<ManagedSuburb>(
        `/api/v1/suburbs/${suburbId}`,
        body,
      );
      return data;
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.suburbsManageAll });
      void qc.invalidateQueries({ queryKey: ["suburbs"] });
    },
  });
}

export function useDeleteSuburb() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (suburbId: string) => {
      await api.delete(`/api/v1/suburbs/${suburbId}`);
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.suburbsManageAll });
      void qc.invalidateQueries({ queryKey: ["suburbs"] });
    },
  });
}
