"use client";

/**
 * Manual attendance that needs an approver.
 *  - POST /sevadars/{id}/attendance answers 409 with an object detail when the
 *    record is back-dated or over the daily cap.
 *  - POST /sevadars/{id}/attendance/review-entries sends it to the approvers.
 */
import { useMutation } from "@tanstack/react-query";
import api from "@/lib/api";
import { getApiErrorDetail } from "@/lib/api-error";
import type {
  AttendanceReviewCreate,
  AttendanceReviewEntryRead,
} from "@/lib/api-types";

export type ReviewRequiredDetail = {
  code: "ATTENDANCE_REVIEW_REQUIRED";
  message: string;
  back_dated: boolean;
  over_daily_cap: boolean;
  days_back: number;
  max_days_back: number;
  max_entries_per_day: number;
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
  return useMutation({
    mutationFn: async (body: AttendanceReviewCreate) => {
      const { data } = await api.post<AttendanceReviewEntryRead>(
        `/api/v1/sevadars/${sevadarId}/attendance/review-entries`,
        body,
      );
      return data;
    },
  });
}
