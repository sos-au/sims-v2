"use client";

/**
 * Physical ID-card register API (Plan 08 Package 2a / Decision 021).
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  IdCardDetail,
  IdCardListResponse,
  IdCardRead,
  IdCardStatus,
  PaperPrintCandidateList,
  PaperPrintRequest,
} from "@/lib/api-types";

export type {
  IdCardDetail,
  IdCardListResponse,
  IdCardRead,
  IdCardStatus,
  PaperPrintCandidateList,
  PaperPrintRequest,
};

export interface IdCardFilters {
  centreId?: string | null;
  sevadarId?: string | null;
  status?: string | null;
  expiresBefore?: string | null;
  q?: string | null;
  limit?: number;
  offset?: number;
}

function listParams(p: IdCardFilters) {
  return {
    ...(p.centreId ? { centre_id: p.centreId } : {}),
    ...(p.sevadarId ? { sevadar_id: p.sevadarId } : {}),
    ...(p.status ? { status: p.status } : {}),
    ...(p.expiresBefore ? { expires_before: p.expiresBefore } : {}),
    ...(p.q ? { q: p.q } : {}),
    limit: p.limit ?? 100,
    offset: p.offset ?? 0,
  };
}

export function useIdCards(p: IdCardFilters, enabled = true) {
  return useQuery({
    queryKey: [
      "id-cards",
      p.centreId ?? "",
      p.sevadarId ?? "",
      p.status ?? "",
      p.expiresBefore ?? "",
      p.q ?? "",
      p.limit ?? 100,
      p.offset ?? 0,
    ],
    enabled,
    queryFn: async () => {
      const { data } = await api.get<IdCardListResponse>("/api/v1/id-cards", {
        params: listParams(p),
      });
      return data;
    },
  });
}

export function useIdCard(cardId: string | null, enabled = true) {
  return useQuery({
    queryKey: ["id-card", cardId],
    enabled: enabled && !!cardId,
    queryFn: async () => {
      const { data } = await api.get<IdCardDetail>(
        `/api/v1/id-cards/${cardId}`,
      );
      return data;
    },
  });
}

export function useLiveIdCard(sevadarId: string | null, enabled = true) {
  const q = useIdCards({ sevadarId, limit: 20 }, enabled && !!sevadarId);
  const live = (q.data?.items ?? []).find((c) =>
    [
      "DRAFT",
      "READY",
      "PRINTED",
      "PRINT_FAILED",
      "DISTRIBUTION_PENDING",
      "ACTIVE",
      "DAMAGED",
    ].includes(c.status),
  );
  return { ...q, live: live ?? null };
}

export function useIssueIdCard() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: {
      sevadar_id: string;
      expires_at?: string | null;
      comments?: string | null;
      initial_status?: "DRAFT" | "READY";
    }) => {
      const { data } = await api.post<IdCardDetail>("/api/v1/id-cards", body);
      return data;
    },
    onSuccess: (data) => {
      void qc.invalidateQueries({ queryKey: ["id-cards"] });
      qc.setQueryData(["id-card", data.id], data);
    },
  });
}

export function useTransitionIdCard(cardId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: {
      to_status: string;
      reason?: string | null;
      expires_at?: string | null;
      comments?: string | null;
      handover?: {
        handed_to: "SELF" | "OTHER";
        handover_details?: string | null;
      };
    }) => {
      const { data } = await api.post<IdCardDetail>(
        `/api/v1/id-cards/${cardId}/transition`,
        body,
      );
      return data;
    },
    onSuccess: (data) => {
      void qc.invalidateQueries({ queryKey: ["id-cards"] });
      qc.setQueryData(["id-card", data.id], data);
    },
  });
}

export function useReplaceIdCard(cardId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body?: {
      expires_at?: string | null;
      comments?: string | null;
    }) => {
      const { data } = await api.post<IdCardDetail>(
        `/api/v1/id-cards/${cardId}/replace`,
        body ?? {},
      );
      return data;
    },
    onSuccess: (data) => {
      void qc.invalidateQueries({ queryKey: ["id-cards"] });
      qc.setQueryData(["id-card", data.id], data);
    },
  });
}

export function usePaperPrintCandidates(
  p: {
    centreId: string | null;
    q?: string | null;
    limit?: number;
    offset?: number;
  },
  enabled = true,
) {
  return useQuery({
    queryKey: [
      "id-card-print-candidates",
      p.centreId ?? "",
      p.q ?? "",
      p.limit ?? 100,
      p.offset ?? 0,
    ],
    enabled: enabled && !!p.centreId,
    queryFn: async () => {
      const { data } = await api.get<PaperPrintCandidateList>(
        "/api/v1/id-cards/print-candidates",
        {
          params: {
            centre_id: p.centreId,
            ...(p.q ? { q: p.q } : {}),
            limit: p.limit ?? 100,
            offset: p.offset ?? 0,
          },
        },
      );
      return data;
    },
  });
}

export async function downloadPaperPrintPdf(body: PaperPrintRequest): Promise<{
  batchId: string;
  itemCount: number;
  skippedMissingPhoto: number;
  filename: string;
}> {
  const res = await api.post("/api/v1/id-cards/paper-print", body, {
    responseType: "blob",
  });
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename = match?.[1] ?? "paper-print.pdf";
  const url = URL.createObjectURL(res.data);
  const a = document.createElement("a");
  a.href = url;
  a.download = decodeURIComponent(filename);
  a.click();
  URL.revokeObjectURL(url);
  return {
    batchId: res.headers["x-id-card-batch-id"] ?? "",
    itemCount: Number(res.headers["x-id-card-item-count"] ?? 0),
    skippedMissingPhoto: Number(
      res.headers["x-id-card-skipped-missing-photo"] ?? 0,
    ),
    filename: decodeURIComponent(filename),
  };
}

export async function downloadBadgyPackage(body: PaperPrintRequest): Promise<{
  batchId: string;
  itemCount: number;
  skippedMissingPhoto: number;
  filename: string;
  packagePassword: string;
}> {
  const res = await api.post("/api/v1/id-cards/badgy-print", body, {
    responseType: "blob",
  });
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename = match?.[1] ?? "badgy-print.zip";
  const url = URL.createObjectURL(res.data);
  const a = document.createElement("a");
  a.href = url;
  a.download = decodeURIComponent(filename);
  a.click();
  URL.revokeObjectURL(url);
  return {
    batchId: res.headers["x-id-card-batch-id"] ?? "",
    itemCount: Number(res.headers["x-id-card-item-count"] ?? 0),
    skippedMissingPhoto: Number(
      res.headers["x-id-card-skipped-missing-photo"] ?? 0,
    ),
    filename: decodeURIComponent(filename),
    packagePassword: res.headers["x-id-card-package-password"] ?? "",
  };
}

/** Download ID-card register rows matching list filters (Spec 10 EXP-06). */
export async function downloadIdCardListCsv(params: {
  centreId?: string | null;
  sevadarId?: string | null;
  status?: string | null;
  expiresBefore?: string | null;
  q?: string | null;
}): Promise<void> {
  const res = await api.get("/api/v1/id-cards/export", {
    params: {
      centre_id: params.centreId || undefined,
      sevadar_id: params.sevadarId || undefined,
      status: params.status || undefined,
      expires_before: params.expiresBefore || undefined,
      q: params.q || undefined,
    },
    responseType: "blob",
  });
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename =
    (match && decodeURIComponent(match[1])) || "id_card_list.csv";
  const url = window.URL.createObjectURL(res.data as Blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}
