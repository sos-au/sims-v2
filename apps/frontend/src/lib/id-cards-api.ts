"use client";

/**
 * Physical ID-card register API (Plan 08 Package 2a / Decision 021).
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import axios from "axios";
import api from "@/lib/api";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";
import type {
  IdCardDetail,
  IdCardBatchRead,
  IdCardBulkTransition,
  IdCardListResponse,
  IdCardRead,
  IdCardStatus,
  IdCardTemplateRead,
  PaperPrintCandidateList,
  PaperPrintRequest,
} from "@/lib/api-types";

export type {
  IdCardDetail,
  IdCardBatchRead,
  IdCardBulkTransition,
  IdCardListResponse,
  IdCardRead,
  IdCardStatus,
  IdCardTemplateRead,
  PaperPrintCandidateList,
  PaperPrintRequest,
};

export interface IdCardFilters {
  centreId?: string | null;
  sevadarId?: string | null;
  status?: string | null;
  q?: string | null;
  limit?: number;
  offset?: number;
}

function listParams(p: IdCardFilters) {
  return {
    ...(p.centreId ? { centre_id: p.centreId } : {}),
    ...(p.sevadarId ? { sevadar_id: p.sevadarId } : {}),
    ...(p.status ? { status: p.status } : {}),
    ...(p.q ? { q: p.q } : {}),
    limit: p.limit ?? 100,
    offset: p.offset ?? 0,
  };
}

export function useIdCards(p: IdCardFilters, enabled = true) {
  return useQuery({
    queryKey: queryKeys.idCards.list(
      p.centreId ?? "",
      p.sevadarId ?? "",
      p.status ?? "",
      p.q ?? "",
      p.limit ?? 100,
      p.offset ?? 0,
    ),
    enabled,
    staleTime: CACHE_POLICY.operational,
    refetchOnMount: "always",
    queryFn: async () => {
      const { data } = await api.get<IdCardListResponse>("/api/v1/id-cards", {
        params: listParams(p),
      });
      return data;
    },
  });
}

/**
 * All ID cards in a centre (optionally filtered to one status), for callers
 * that need the complete set rather than one page — e.g. Paper Print's row
 * set. /api/v1/id-cards caps `limit` at 500 per page, so this loops pages
 * until exhausted instead of requesting one oversized page: a request above
 * 500 is rejected outright (422), and even a same-size request would
 * silently miss cards past the cap for a centre with more than 500.
 */
export function useAllIdCards(
  p: { centreId: string | null; status?: string | null },
  enabled = true,
) {
  const PAGE = 500;
  return useQuery({
    queryKey: [
      ...queryKeys.idCards.all,
      "full",
      p.centreId ?? "",
      p.status ?? "",
    ],
    enabled: enabled && !!p.centreId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const items: IdCardListResponse["items"] = [];
      let offset = 0;
      for (;;) {
        const { data } = await api.get<IdCardListResponse>("/api/v1/id-cards", {
          params: {
            centre_id: p.centreId,
            ...(p.status ? { status: p.status } : {}),
            limit: PAGE,
            offset,
          },
        });
        items.push(...data.items);
        offset += PAGE;
        if (data.items.length < PAGE || offset >= data.total) break;
      }
      return items;
    },
  });
}

export function useIdCard(cardId: string | null, enabled = true) {
  return useQuery({
    queryKey: queryKeys.idCards.detail(cardId),
    enabled: enabled && !!cardId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<IdCardDetail>(
        `/api/v1/id-cards/${cardId}`,
      );
      return data;
    },
  });
}

export function useIdCardQrImage(cardId: string | null, enabled = true) {
  return useQuery({
    queryKey: queryKeys.idCards.qrImage(cardId),
    enabled: enabled && !!cardId,
    staleTime: CACHE_POLICY.operational,
    retry: false,
    queryFn: async () => {
      try {
        const { data } = await api.get<Blob>(
          `/api/v1/id-cards/${cardId}/qr-image`,
          { responseType: "blob" },
        );
        return data;
      } catch (error) {
        if (axios.isAxiosError(error) && error.response?.data instanceof Blob) {
          const body = await error.response.data.text();
          let parsed: { detail?: unknown } | null = null;
          try {
            parsed = JSON.parse(body) as { detail?: unknown };
          } catch {
            parsed = null;
          }
          if (typeof parsed?.detail === "string") {
            throw new Error(parsed.detail);
          }
        }
        throw error;
      }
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

export function useIdCardTemplates(centreId: string | null, enabled = true) {
  return useQuery({
    queryKey: queryKeys.idCards.templates(centreId ?? ""),
    enabled: enabled && !!centreId,
    staleTime: CACHE_POLICY.reference,
    queryFn: async () => {
      const { data } = await api.get<IdCardTemplateRead[]>(
        "/api/v1/id-cards/templates",
        { params: { centre_id: centreId } },
      );
      return data;
    },
  });
}

export function useIdCardBatches(centreId: string | null, enabled = true) {
  return useQuery({
    queryKey: queryKeys.idCards.batches(centreId ?? ""),
    enabled: enabled && !!centreId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<IdCardBatchRead[]>(
        "/api/v1/id-cards/batches",
        { params: { centre_id: centreId, limit: 20 } },
      );
      return data;
    },
  });
}

export function downloadBadgyTemplate(template: IdCardTemplateRead): void {
  const body = JSON.stringify(
    {
      schema_version: 1,
      template_key: template.template_key,
      version: template.version,
      sos_label: template.sos_label,
      return_address_label: template.return_address_label,
      badgy_barcode_template: template.badgy_barcode_template,
      badgy_local_root: template.badgy_local_root,
      card_id_column: template.card_id_column,
    },
    null,
    2,
  );
  const url = URL.createObjectURL(
    new Blob([body], { type: "application/json;charset=utf-8" }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = `badgy-template-${template.version}.json`;
  a.click();
  URL.revokeObjectURL(url);
}

export function useIssueIdCard() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: {
      sevadar_id: string;
      comments?: string | null;
      initial_status?: "DRAFT" | "READY";
    }) => {
      const { data } = await api.post<IdCardDetail>("/api/v1/id-cards", body);
      return data;
    },
    onSuccess: (data) => {
      void qc.invalidateQueries({ queryKey: queryKeys.idCards.all });
      void qc.invalidateQueries({
        queryKey: queryKeys.idCards.printCandidatesAll,
      });
      qc.setQueryData(queryKeys.idCards.detail(data.id), data);
    },
  });
}

export function useTransitionIdCard(cardId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: {
      to_status: string;
      reason?: string | null;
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
    onSuccess: async (data) => {
      await qc.invalidateQueries({
        queryKey: queryKeys.idCards.all,
        refetchType: "all",
      });
      await qc.invalidateQueries({
        queryKey: queryKeys.idCards.printCandidatesAll,
        refetchType: "all",
      });
      qc.setQueryData(queryKeys.idCards.detail(data.id), data);
    },
  });
}

export function useBulkTransitionIdCards() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: IdCardBulkTransition) => {
      const { data } = await api.post("/api/v1/id-cards/bulk-transition", body);
      return data;
    },
    onSuccess: async () => {
      await qc.invalidateQueries({
        queryKey: queryKeys.idCards.all,
        refetchType: "all",
      });
      await qc.invalidateQueries({
        queryKey: queryKeys.idCards.printCandidatesAll,
        refetchType: "all",
      });
    },
  });
}

export function useReplaceIdCard(cardId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body?: { comments?: string | null }) => {
      const { data } = await api.post<IdCardDetail>(
        `/api/v1/id-cards/${cardId}/replace`,
        body ?? {},
      );
      return data;
    },
    onSuccess: (data) => {
      void qc.invalidateQueries({ queryKey: queryKeys.idCards.all });
      void qc.invalidateQueries({
        queryKey: queryKeys.idCards.printCandidatesAll,
      });
      qc.setQueryData(queryKeys.idCards.detail(data.id), data);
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
    queryKey: queryKeys.idCards.printCandidates(
      p.centreId ?? "",
      p.q ?? "",
      p.limit ?? 100,
      p.offset ?? 0,
    ),
    enabled: enabled && !!p.centreId,
    staleTime: CACHE_POLICY.operational,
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

/** Axios blob errors hide JSON `detail`; recover it for toasts. */
export async function printDownloadErrorMessage(
  error: unknown,
  fallback: string,
): Promise<string> {
  if (!axios.isAxiosError(error)) {
    return error instanceof Error && error.message ? error.message : fallback;
  }
  const data = error.response?.data;
  if (typeof data === "string" && data.trim()) {
    try {
      const parsed = JSON.parse(data) as { detail?: unknown };
      if (typeof parsed.detail === "string" && parsed.detail.trim()) {
        return parsed.detail;
      }
    } catch {
      return data.trim();
    }
  }
  if (typeof Blob !== "undefined" && data instanceof Blob) {
    try {
      const text = (await data.text()).trim();
      if (text) {
        try {
          const parsed = JSON.parse(text) as { detail?: unknown };
          if (typeof parsed.detail === "string" && parsed.detail.trim()) {
            return parsed.detail;
          }
        } catch {
          return text;
        }
      }
    } catch {
      // Fall through to generic detail / fallback.
    }
  }
  const detail = (data as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  return fallback;
}

export async function downloadPaperPrintPdf(body: PaperPrintRequest): Promise<{
  itemCount: number;
  skippedMissingPhoto: number;
  placeholderCount: number;
  filename: string;
}> {
  try {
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
      itemCount: Number(res.headers["x-id-card-item-count"] ?? 0),
      skippedMissingPhoto: Number(
        res.headers["x-id-card-skipped-missing-photo"] ?? 0,
      ),
      placeholderCount: Number(res.headers["x-id-card-placeholder-count"] ?? 0),
      filename: decodeURIComponent(filename),
    };
  } catch (error) {
    throw new Error(
      await printDownloadErrorMessage(error, "Paper print failed."),
    );
  }
}

export async function downloadBadgyPackage(body: PaperPrintRequest): Promise<{
  itemCount: number;
  skippedMissingPhoto: number;
  placeholderCount: number;
  filename: string;
  packagePassword: string;
}> {
  try {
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
      itemCount: Number(res.headers["x-id-card-item-count"] ?? 0),
      skippedMissingPhoto: Number(
        res.headers["x-id-card-skipped-missing-photo"] ?? 0,
      ),
      placeholderCount: Number(res.headers["x-id-card-placeholder-count"] ?? 0),
      filename: decodeURIComponent(filename),
      packagePassword: res.headers["x-id-card-package-password"] ?? "",
    };
  } catch (error) {
    throw new Error(
      await printDownloadErrorMessage(error, "Badgy print failed."),
    );
  }
}

/** Download ID-card register rows matching list filters (Spec 10 EXP-06). */
export async function downloadIdCardListCsv(params: {
  centreId?: string | null;
  sevadarId?: string | null;
  status?: string | null;
  q?: string | null;
}): Promise<void> {
  const res = await api.get("/api/v1/id-cards/export", {
    params: {
      centre_id: params.centreId || undefined,
      sevadar_id: params.sevadarId || undefined,
      status: params.status || undefined,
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
