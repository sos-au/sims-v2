"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { queryKeys } from "@/lib/query-keys";
import type { TourHost } from "@/lib/tour-allocation";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import type {
  TourAvailabilityPreview,
  TourAvailabilityResult,
} from "@/lib/api-types";

const base = (host: TourHost, eventId: string) =>
  `/api/v1/tour-eoi/allocation/${host}/${encodeURIComponent(eventId)}/spreadsheet`;

export async function downloadAllocationSpreadsheet(
  host: TourHost,
  eventId: string,
  signal: AbortSignal,
) {
  const res = await withTotpStepUp(() =>
    api.get<Blob>(base(host, eventId), {
      responseType: "blob",
      signal,
      timeout: 120_000,
    }),
  );
  if (signal.aborted) return;
  const url = URL.createObjectURL(res.data);
  try {
    const link = document.createElement("a");
    link.href = url;
    link.download = `${host}-allocations.zip`;
    document.body.appendChild(link);
    try {
      link.click();
    } finally {
      link.remove();
    }
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

const multipart = {
  headers: { "Content-Type": "multipart/form-data" },
  timeout: 120_000,
};
export async function previewAllocationSpreadsheet(
  host: TourHost,
  eventId: string,
  file: File,
  signal: AbortSignal,
) {
  const body = new FormData();
  body.append("file", file);
  return (
    await withTotpStepUp(() =>
      api.post<TourAvailabilityPreview>(
        base(host, eventId) + "/preview",
        body,
        { ...multipart, signal },
      ),
    )
  ).data;
}

export function useConfirmAllocationSpreadsheet(
  host: TourHost,
  eventId: string,
) {
  const qc = useQueryClient();
  return useMutation({
    gcTime: 0,
    retry: false,
    mutationFn: async ({ file, token }: { file: File; token: string }) => {
      const body = new FormData();
      body.append("file", file);
      body.append("preview_token", token);
      return (
        await withTotpStepUp(() =>
          api.post<TourAvailabilityResult>(
            base(host, eventId) + "/confirm",
            body,
            multipart,
          ),
        )
      ).data;
    },
    // A timeout after confirmation is not proof the review was not saved.
    onSettled: () =>
      Promise.all([
        qc.invalidateQueries({
          queryKey: [...queryKeys.tourEoi.all, "allocation", host],
        }),
        qc.invalidateQueries({ queryKey: queryKeys.allocation.reportAll }),
      ]),
  });
}
