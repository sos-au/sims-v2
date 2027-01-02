"use client";

/**
 * Manual attendance that needs an approver.
 *  - POST /sevadars/{id}/attendance answers 409 with an object detail when the
 *    record is past the day limit or over the daily cap.
 *  - POST /sevadars/{id}/attendance/review-entries sends it to the approvers.
 */
import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import api from "@/lib/api";
import { getApiErrorDetail } from "@/lib/api-error";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";
import type {
  AttendanceReviewBulkResponse,
  AttendanceReviewCount,
  AttendanceReviewCreate,
  AttendanceReviewEntryRead,
  AttendanceReviewPage,
  AttendanceReviewSettingsBody,
} from "@/lib/api-types";

export type ReviewRequiredDetail = {
  code: "ATTENDANCE_REVIEW_REQUIRED";
  message: string;
  back_dated: boolean;
  over_daily_cap: boolean;
};

export function isReviewRequired(error: unknown): ReviewRequiredDetail | null {
  const status = (error as { response?: { status?: unknown } } | null)?.response
    ?.status;
  if (status !== 409) return null;
  const detail = getApiErrorDetail(error);
  if (typeof detail !== "object" || detail === null) return null;
  const candidate = detail as Partial<ReviewRequiredDetail>;
  return candidate.code === "ATTENDANCE_REVIEW_REQUIRED"
    ? (candidate as ReviewRequiredDetail)
    : null;
}

export function useSubmitReviewEntry(sevadarId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (body: AttendanceReviewCreate) => {
      const { data } = await api.post<AttendanceReviewEntryRead>(
        `/api/v1/sevadars/${sevadarId}/attendance/review-entries`,
        body,
      );
      return data;
    },
    onSuccess: () => reviewKeys(client),
  });
}

export const REVIEW_PAGE_SIZE = 50;
export const REVIEW_COUNT_REFETCH_MS = 60_000;
export type ReviewView = "waiting" | "mine";

function reviewKeys(client: QueryClient) {
  return client.invalidateQueries({ queryKey: queryKeys.attendanceReview.all });
}

export function useReviewEntries(
  view: ReviewView,
  centreId: string | null,
  offset: number,
  enabled = true,
) {
  return useQuery({
    queryKey: queryKeys.attendanceReview.list(view, centreId, offset),
    enabled,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<AttendanceReviewPage>(
        "/api/v1/attendance/review-entries",
        {
          params: {
            view,
            centre_id: centreId ?? undefined,
            limit: REVIEW_PAGE_SIZE,
            offset,
          },
        },
      );
      return data;
    },
  });
}

export function useReviewCount(enabled = true) {
  return useQuery({
    queryKey: queryKeys.attendanceReview.count,
    enabled,
    staleTime: CACHE_POLICY.operational,
    refetchInterval: REVIEW_COUNT_REFETCH_MS,
    queryFn: async () => {
      const { data } = await api.get<AttendanceReviewCount>(
        "/api/v1/attendance/review-entries/count",
      );
      return data.waiting;
    },
  });
}

/** Reads only `queue_on`, so the limits stay private to those who may see them. */
export function useReviewQueueOn(enabled: boolean) {
  return useQuery({
    queryKey: queryKeys.attendanceReview.queueOn,
    enabled,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<AttendanceReviewCount>(
        "/api/v1/attendance/review-entries/count",
      );
      return data.queue_on;
    },
  });
}

type DecisionInput = {
  id: string;
  row_version: number;
  note?: string;
  share_note?: boolean;
};

export function useDecideReviewEntry(decision: "approve" | "reject") {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, ...body }: DecisionInput) => {
      const { data } = await api.post(
        `/api/v1/attendance/review-entries/${id}/${decision}`,
        body,
      );
      return data;
    },
    // A 409 means someone else decided first, so refresh on failure too.
    onSettled: () => reviewKeys(client),
  });
}

export function useBulkApproveReviewEntries() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (items: { id: string; row_version: number }[]) => {
      const { data } = await api.post<AttendanceReviewBulkResponse>(
        "/api/v1/attendance/review-entries/approve",
        { items },
      );
      return data.results;
    },
    onSettled: () => reviewKeys(client),
  });
}

export function useReviewSettings(enabled = true) {
  return useQuery({
    enabled,
    queryKey: queryKeys.attendanceReview.settings,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<AttendanceReviewSettingsBody>(
        "/api/v1/attendance/review-settings",
      );
      return data;
    },
  });
}

export function useSaveReviewSettings() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (body: AttendanceReviewSettingsBody) => {
      const { data } = await api.put<AttendanceReviewSettingsBody>(
        "/api/v1/attendance/review-settings",
        body,
      );
      return data;
    },
    onSuccess: () => reviewKeys(client),
  });
}

/** Plain refusal text from the API, shown as it arrives. */
export function reviewErrorMessage(error: unknown, fallback: string): string {
  const detail = getApiErrorDetail(error);
  return typeof detail === "string" && detail.trim() ? detail : fallback;
}
