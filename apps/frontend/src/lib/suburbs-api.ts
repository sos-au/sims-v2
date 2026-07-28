"use client";

/** Suburb reference data for the state-scoped suburb dropdown. */
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";

export interface SuburbOption {
  name: string;
  postcode: string | null;
  state: string;
}

/** All suburbs for a state (VIC / NSW / …). Cached aggressively — reference data. */
export function useSuburbs(state: string | null | undefined) {
  return useQuery({
    queryKey: ["suburbs", state ?? ""],
    enabled: !!state,
    staleTime: 60 * 60 * 1000,
    queryFn: async () => {
      const { data } = await api.get<SuburbOption[]>("/api/v1/suburbs", {
        params: { state },
      });
      return data;
    },
  });
}
