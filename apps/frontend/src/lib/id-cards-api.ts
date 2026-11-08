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
  CardHistory,
  IdCardDetail,
  IdCardBulkTransition,
  IdCardListResponse,
  IdCardRead,
  IdCardStatus,
  IdCardTransition,
  PaperPrintRequest,
} from "@/lib/api-types";

export type {
  CardHistory,
  IdCardDetail,
  IdCardBulkTransition,
  IdCardListResponse,
  IdCardRead,
  IdCardStatus,
  IdCardTransition,
  PaperPrintRequest,
};

export interface IdCardFilters {
  centreId?: string | null;
  sevadarId?: string | null;
  statuses?: string[];
  q?: string | null;
  limit?: number;
  offset?: number;
}

// The API reads a repeated `status=A&status=B`, not axios's default `status[]=A`.
const REPEATED_PARAMS = { indexes: null } as const;

function listParams(p: IdCardFilters) {
  return {
    ...(p.centreId ? { centre_id: p.centreId } : {}),
    ...(p.sevadarId ? { sevadar_id: p.sevadarId } : {}),
    ...(p.statuses?.length ? { status: p.statuses } : {}),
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
      p.statuses ?? [],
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
        paramsSerializer: REPEATED_PARAMS,
      });
      return data;
    },
  });
}

/**
 * All ID cards matching a centre or Sevadar filter, optionally narrowed to one
 * status. Callers needing the complete set rather than one page — e.g. Paper
 * Print or a profile's card history — use this hook. The list endpoint caps
 * `limit` at 500 per page, so this loops pages until exhausted.
 */
export function useAllIdCards(
  p: {
    centreId?: string | null;
    sevadarId?: string | null;
    status?: string | null;
  },
  enabled = true,
) {
  const PAGE = 500;
  return useQuery({
    queryKey: [
      ...queryKeys.idCards.all,
      "full",
      p.centreId ?? "",
      p.sevadarId ?? "",
      p.status ?? "",
    ],
    enabled: enabled && (!!p.centreId || !!p.sevadarId),
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const items: IdCardListResponse["items"] = [];
      let offset = 0;
      for (;;) {
        const { data } = await api.get<IdCardListResponse>("/api/v1/id-cards", {
          params: {
            ...(p.centreId ? { centre_id: p.centreId } : {}),
            ...(p.sevadarId ? { sevadar_id: p.sevadarId } : {}),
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

// The POST /id-cards route no longer exists; the screen tasks remove this hook.
export function useIssueIdCard() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: {
      sevadar_id: string;
      comments?: string | null;
    }) => {
      const { data } = await api.post<IdCardDetail>("/api/v1/id-cards", body);
      return data;
    },
    onSuccess: (data) => {
      void qc.invalidateQueries({ queryKey: queryKeys.idCards.all });
      qc.setQueryData(queryKeys.idCards.detail(data.id), data);
    },
  });
}

export function useTransitionIdCard(cardId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: IdCardTransition) => {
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
      void qc.invalidateQueries({
        queryKey: queryKeys.idCards.history(data.sevadar_id),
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
      void qc.invalidateQueries({ queryKey: queryKeys.idCards.historyAll });
    },
  });
}

// The replace route no longer exists; the screen tasks remove this hook.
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
      qc.setQueryData(queryKeys.idCards.detail(data.id), data);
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
  statuses?: string[];
  q?: string | null;
}): Promise<void> {
  const res = await api.get("/api/v1/id-cards/export", {
    params: {
      centre_id: params.centreId || undefined,
      sevadar_id: params.sevadarId || undefined,
      status: params.statuses?.length ? params.statuses : undefined,
      q: params.q || undefined,
    },
    paramsSerializer: REPEATED_PARAMS,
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

export function useCardHistory(sevadarId: string | null, enabled = true) {
  return useQuery({
    queryKey: queryKeys.idCards.history(sevadarId),
    enabled: enabled && !!sevadarId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<CardHistory>("/api/v1/id-cards/history", {
        params: { sevadar_id: sevadarId },
      });
      return data;
    },
  });
}

function useCardLifecycle(cardId: string, action: "reinstate" | "issue-new") {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { reason: string }) => {
      const { data } = await api.post<IdCardDetail>(
        `/api/v1/id-cards/${cardId}/${action}`,
        body,
      );
      return data;
    },
    onSuccess: async (data) => {
      // issue-new returns the new card, so the old card is only refetched.
      qc.setQueryData(queryKeys.idCards.detail(data.id), data);
      await Promise.all([
        qc.invalidateQueries({
          queryKey: queryKeys.idCards.all,
          refetchType: "all",
        }),
        qc.invalidateQueries({ queryKey: queryKeys.idCards.detail(cardId) }),
        qc.invalidateQueries({
          queryKey: queryKeys.idCards.history(data.sevadar_id),
        }),
        qc.invalidateQueries({ queryKey: queryKeys.sevadar(data.sevadar_id) }),
      ]);
    },
  });
}

/** Put a revoked card back in use. The server's refusal text is left as sent. */
export function useReinstateCard(cardId: string) {
  return useCardLifecycle(cardId, "reinstate");
}

/** Close a revoked card and start a new one for the same sevadar. */
export function useIssueNewCard(cardId: string) {
  return useCardLifecycle(cardId, "issue-new");
}
