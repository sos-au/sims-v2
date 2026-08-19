"use client";

import api from "@/lib/api";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

export type TemporarySubjectRecord = {
  id: string;
  centre_id: string;
  centre_name?: string | null;
  first_name?: string | null;
  last_name?: string | null;
  mobile?: string | null;
  email?: string | null;
  status: "ACTIVE" | "LINKED" | "ENDED";
  collected_at: string;
  notes?: string | null;
  active_card_code?: string | null;
  active_card_assignment_id?: string | null;
};

export function useTemporarySubjects(centreId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.temporarySubjects(centreId ?? ""),
    enabled: !!centreId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<{ items: TemporarySubjectRecord[] }>(
        "/api/v1/temporary-subjects",
        { params: { centre_id: centreId } },
      );
      return data;
    },
  });
}

export function useCreateTemporarySubject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: {
      centre_id: string;
      first_name?: string | null;
      last_name?: string | null;
      mobile?: string | null;
      notes?: string | null;
    }) => {
      const { data } = await api.post<TemporarySubjectRecord>(
        "/api/v1/temporary-subjects",
        body,
      );
      return data;
    },
    onSuccess: async (data) => {
      await qc.invalidateQueries({
        queryKey: queryKeys.temporarySubjects(data.centre_id),
      });
    },
  });
}

export function useIssueTemporaryCard(subjectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: {
      centre_id: string;
      check_in?: boolean;
      idempotency_key: string;
      event_id: string;
      session_key: string;
    }) => {
      const { data } = await api.post<{
        subject: TemporarySubjectRecord;
        display_code: string;
        bearer_token: string;
        attendance_id?: string | null;
        assignment_id?: string | null;
      }>(`/api/v1/temporary-subjects/${subjectId}/issue-card`, body);
      return data;
    },
    onSuccess: async (data) => {
      await qc.invalidateQueries({
        queryKey: queryKeys.temporarySubjects(data.subject.centre_id),
      });
    },
  });
}
