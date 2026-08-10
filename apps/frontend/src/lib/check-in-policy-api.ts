"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type { CheckInRuleRead, CheckInRuleUpsert } from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

export function useCheckInRules(
  centreId: string | null | undefined,
  enabled = true,
) {
  return useQuery({
    queryKey: queryKeys.checkInRules(centreId),
    enabled: Boolean(centreId) && enabled,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<CheckInRuleRead[]>(
        "/api/v1/check-in-rules",
        { params: { centre_id: centreId, include_inactive: true } },
      );
      return data;
    },
  });
}

export function useUpsertCheckInRule() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: CheckInRuleUpsert) => {
      const { data } = await api.put<CheckInRuleRead>(
        "/api/v1/check-in-rules",
        body,
      );
      return data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.checkInRulesAll });
    },
  });
}
