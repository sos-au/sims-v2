"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import api from "@/lib/api";

export const PERSON_DELETION_REASONS = [
  "DUPLICATE_RECORD",
  "DATA_CORRECTION",
  "SUBJECT_REQUEST",
  "DECEASED",
  "MIGRATION_CLEANUP",
  "OTHER",
] as const;
export type PersonDeletionReason = (typeof PERSON_DELETION_REASONS)[number];
export type DeletionBlocker = {
  code: string;
  message: string;
  details: Record<string, unknown>[];
};
export type DeletionGroup = {
  key: string;
  count: number;
  details: Record<string, unknown>[];
};
export type PersonDeletionPreflight = {
  subject_type: "SANGAT" | "SEVADAR";
  subject_id: string;
  centre_id: string | null;
  groups: DeletionGroup[];
  blockers: DeletionBlocker[];
  required_confirmations: string[];
  review_request_id: string | null;
  review_request_status?: string | null;
  review_request_action?: string | null;
};
export type PersonDeletionRequest = {
  confirmed: boolean;
  confirmations: string[];
  physical_card_returned?: boolean | null;
  reason_code?: PersonDeletionReason | null;
};
export type PersonDeletionResponse = {
  operation_id: string;
  status: string;
  preflight: PersonDeletionPreflight;
};

export async function getPersonDeletionPreflight(
  type: "SANGAT" | "SEVADAR",
  id: string,
  physicalCardReturned: boolean | null = null,
) {
  const resource = type === "SANGAT" ? "sangat" : "sevadar";
  const params =
    physicalCardReturned === null
      ? undefined
      : { physical_card_returned: physicalCardReturned };
  const { data } = await api.get<PersonDeletionPreflight>(
    `/api/v1/person-deletion/${resource}/${id}`,
    { params },
  );
  return data;
}

export async function deletePerson(
  type: "SANGAT" | "SEVADAR",
  id: string,
  request: PersonDeletionRequest,
) {
  const resource = type === "SANGAT" ? "sangat" : "sevadar";
  const { data } = await api.post<PersonDeletionResponse>(
    `/api/v1/person-deletion/${resource}/${id}`,
    request,
  );
  return data;
}

export async function retryPersonDeletion(operationId: string) {
  await api.post(`/api/v1/person-deletion/operations/${operationId}/retry`);
}

export const DELETION_REVIEW_ACTIONS = [
  "PERSON_DELETE_REVIEW_RESOLVED",
  "PERSON_DELETE_APPROVED",
] as const;
export type DeletionReviewAction = (typeof DELETION_REVIEW_ACTIONS)[number];

export async function resolveDeletionReview(
  reviewId: string,
  action: DeletionReviewAction,
) {
  await api.post(`/api/v1/person-deletion/reviews/${reviewId}/resolve`, {
    action,
  });
}

export function usePersonDeletionPreflight(
  type: "SANGAT" | "SEVADAR",
  id: string,
  enabled = true,
  physicalCardReturned: boolean | null = null,
) {
  return useQuery({
    queryKey: ["person-deletion", type, id, physicalCardReturned],
    queryFn: () => getPersonDeletionPreflight(type, id, physicalCardReturned),
    enabled,
  });
}

export function useDeletePerson() {
  return useMutation({
    mutationFn: ({
      type,
      id,
      request,
    }: {
      type: "SANGAT" | "SEVADAR";
      id: string;
      request: PersonDeletionRequest;
    }) => deletePerson(type, id, request),
  });
}

export function useResolveDeletionReview() {
  return useMutation({
    mutationFn: ({
      reviewId,
      action,
    }: {
      reviewId: string;
      action: DeletionReviewAction;
    }) => resolveDeletionReview(reviewId, action),
  });
}

export function useRetryPersonDeletion() {
  return useMutation({ mutationFn: retryPersonDeletion });
}
