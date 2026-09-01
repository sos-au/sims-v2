"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import api from "@/lib/api";

export type DuplicateEmergencyContact = {
  name: string;
  phone?: string | null;
  relationship?: string | null;
  is_primary?: boolean;
};

export type DuplicateEmergencyContactDecision = {
  contact: DuplicateEmergencyContact;
  decision: "KEEP_EXISTING" | "USE_SUBMITTED" | "LEAVE_UNCHANGED";
};

export type DuplicateCandidate = {
  candidate_id: string;
  first_name?: string | null;
  last_name?: string | null;
  mobile?: string | null;
  email?: string | null;
  centre_id?: string | null;
  centre_name?: string | null;
  suburb?: string | null;
  emergency_contacts: DuplicateEmergencyContact[];
  score: number;
  candidate_scores?: Record<string, number>;
  reasons: string[];
};

export type DuplicateMatchRequest = {
  centre_id: string;
  first_name?: string | null;
  last_name?: string | null;
  name?: string | null;
  mobile?: string | null;
  email?: string | null;
  suburb?: string | null;
  emergency_contacts?: DuplicateEmergencyContact[];
  exclude_sangat_id?: string | null;
};

export type DuplicateReviewInput = {
  centre_id: string;
  candidate_ids: string[];
  candidate_scores?: Record<string, number>;
  score: number;
  field_decisions: Record<
    string,
    string | Record<string, string> | DuplicateEmergencyContactDecision[]
  >;
  action: "USE_EXISTING" | "CREATE_SEPARATE";
  result_sangat_id?: string | null;
  linked_sangat_id?: string | null;
};

export async function findDuplicateCandidates(
  request: DuplicateMatchRequest,
): Promise<DuplicateCandidate[]> {
  const { data } = await api.post<DuplicateCandidate[]>(
    "/api/v1/duplicate-matching/candidates",
    request,
  );
  return data;
}

export async function recordDuplicateReview(
  review: DuplicateReviewInput,
): Promise<DuplicateReviewInput & { id: string }> {
  const { data } = await api.post<DuplicateReviewInput & { id: string }>(
    "/api/v1/duplicate-matching/reviews",
    review,
  );
  return data;
}

export function useDuplicateCandidates(request: DuplicateMatchRequest | null) {
  return useQuery({
    queryKey: ["duplicate-matching", request],
    enabled: request !== null,
    queryFn: () => findDuplicateCandidates(request as DuplicateMatchRequest),
  });
}

export function useRecordDuplicateReview() {
  return useMutation({ mutationFn: recordDuplicateReview });
}
