"use client";

import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import type { TourEoiSettings, TourEoiSettingsWrite } from "@/lib/api-types";
import { queryKeys } from "@/lib/query-keys";

const endpoint = "/api/v1/tour-eoi/settings";

export function useTourEoiSettings(enabled: boolean) {
  return useQuery({
    queryKey: queryKeys.tourEoiSettings,
    enabled,
    refetchOnWindowFocus: false,
    queryFn: async ({ signal }) =>
      (await api.get<TourEoiSettings>(endpoint, { signal })).data,
  });
}

// Deliberately a request, not a useMutation: TanStack retains both mutation
// variables and Axios errors (including request bodies). Only the redacted
// read model returned by the server belongs in the query cache.
export async function saveTourEoiSettings(body: TourEoiSettingsWrite) {
  return (await api.put<TourEoiSettings>(endpoint, body)).data;
}
