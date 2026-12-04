import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  TourEventSevaPreview,
  TourEventSevaResult,
  TourEventSevaRoster,
} from "@/lib/api-types";
import { queryKeys } from "@/lib/query-keys";
import { SEVA_ASSIGNMENTS_KEY } from "@/lib/seva-assignments-api";
import type { TourHost } from "@/lib/tour-allocation";

function endpoint(host: TourHost, eventId: string) {
  return `/api/v1/tour-eoi/allocation/${host}/${encodeURIComponent(eventId)}/event-seva`;
}

export function useEventSevaPreview(host: TourHost, eventId: string) {
  return useMutation({
    gcTime: 0,
    retry: false,
    mutationFn: async (dates: string[]) =>
      (
        await api.post<TourEventSevaPreview>(
          endpoint(host, eventId) + "/preview",
          { dates },
        )
      ).data,
  });
}

export function useConfirmEventSeva(host: TourHost, eventId: string) {
  const qc = useQueryClient();
  return useMutation({
    gcTime: 0,
    retry: false,
    mutationFn: async (body: {
      dates: string[];
      preview_token: string;
      confirm_replacements?: boolean;
    }) =>
      (
        await api.post<TourEventSevaResult>(
          endpoint(host, eventId) + "/confirm",
          body,
        )
      ).data,
    onSettled: () =>
      Promise.all([
        qc.invalidateQueries({
          queryKey: [...queryKeys.tourEoi.all, "allocation", host, eventId],
        }),
        qc.invalidateQueries({ queryKey: queryKeys.allocation.reportAll }),
        qc.invalidateQueries({ queryKey: ["seva"] }),
        qc.invalidateQueries({ queryKey: [SEVA_ASSIGNMENTS_KEY] }),
        qc.invalidateQueries({ queryKey: ["seva-report"] }),
      ]),
  });
}

export function useEventSevaRoster(
  host: TourHost,
  eventId: string,
  offset: number,
  limit: number,
  accessKey: string,
) {
  return useQuery({
    queryKey: [
      ...queryKeys.tourEoi.all,
      "allocation",
      host,
      eventId,
      "event-seva",
      accessKey,
      offset,
      limit,
    ],
    gcTime: 0,
    queryFn: async ({ signal }) =>
      (
        await api.get<TourEventSevaRoster>(endpoint(host, eventId), {
          signal,
          params: { offset, limit },
        })
      ).data,
  });
}
