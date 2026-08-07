"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type { CheckInRuleRead, CheckInRuleUpsert } from "@/lib/api-types";

export function useCheckInRules(
  centreId: string | null | undefined,
  enabled = true,
) {
  return useQuery({
    queryKey: ["check-in-rules", centreId],
    enabled: Boolean(centreId) && enabled,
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
      queryClient.invalidateQueries({ queryKey: ["check-in-rules"] });
    },
  });
}
