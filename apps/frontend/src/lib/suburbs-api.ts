"use client";

/** Suburb reference data for the state-scoped suburb dropdown. */
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import type { SuburbOption } from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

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
