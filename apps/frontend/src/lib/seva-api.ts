"use client";

/**
 * Seva management data layer — list / create / update a sevadar's seva.
 *  - GET   /sevadars/{id}/seva  -> SevaRecord[]  (newest first, for the mgmt view)
 *  - POST  /sevadars/{id}/seva  -> SevaRecord    (explicit event_id required)
 *  - PATCH /seva/{id}           -> SevaRecord    (edit + finish)
 *
 * All mutations invalidate BOTH ['seva', sevadarId] (this list) and
 * ['sevadar', sevadarId] (the profile/history, which also shows seva).
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type { SevaCreate, SevaRecord, SevaUpdate } from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

/** List a sevadar's seva (active + past), newest first. */
export function useSevaList(sevadarId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.seva(sevadarId),
    enabled: !!sevadarId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<SevaRecord[]>(
        `/api/v1/sevadars/${sevadarId}/seva`,
      );
      return data;
    },
  });
}

/** Create a new ACTIVE seva for the sevadar. */
export function useCreateSeva(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: SevaCreate) => {
      const { data } = await api.post<SevaRecord>(
        `/api/v1/sevadars/${sevadarId}/seva`,
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.seva(sevadarId) });
      qc.invalidateQueries({ queryKey: queryKeys.sevadar(sevadarId) });
      qc.invalidateQueries({ queryKey: ["seva-assignments"] });
    },
  });
}

/** Update a seva (edit fields, or finish = status CLOSED + end_date). */
export function useUpdateSeva(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      sevaId,
      body,
    }: {
      sevaId: string;
      body: SevaUpdate;
    }) => {
      const { data } = await api.patch<SevaRecord>(
        `/api/v1/seva/${sevaId}`,
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.seva(sevadarId) });
      qc.invalidateQueries({ queryKey: queryKeys.sevadar(sevadarId) });
      qc.invalidateQueries({ queryKey: ["seva-assignments"] });
    },
  });
}
