"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

export type IntakeState =
  | "RECEIVED"
  | "INVALID"
  | "UNMATCHED"
  | "SUGGESTIONS_READY"
  | "MATCHED"
  | "TEMPORARY_SUBJECT"
  | "NEEDS_INFORMATION"
  | "NOT_A_MATCH"
  | "PUBLISHED"
  | "REJECTED";

export type IntakeCandidate = {
  target_kind: "PERMANENT" | "TEMPORARY";
  target_id: string;
  score: number;
  signals: string[];
  algorithm_version: string;
};

export type IntakeRecord = {
  id: string;
  batch_id: string;
  centre_id: string;
  source_row_reference: string;
  raw_first_name?: string | null;
  raw_last_name?: string | null;
  raw_mobile?: string | null;
  raw_email?: string | null;
  raw_centre_location?: string | null;
  raw_vaccination_status?: string | null;
  raw_visitor_status?: string | null;
  raw_company_name?: string | null;
  raw_signed_declaration?: string | null;
  event_time?: string | null;
  event_end_time?: string | null;
  state: IntakeState;
  row_version: number;
  validation_warnings: string[];
  candidates: IntakeCandidate[];
};

export type CsvImportInput = {
  centre_id: string;
  source_revision: string;
  file: File;
};

export function useAttendanceIntakeRecords(
  centreId: string | null,
  state: IntakeState | "ALL",
) {
  return useQuery({
    queryKey: queryKeys.attendanceIntake.records(centreId ?? "", state),
    enabled: !!centreId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<IntakeRecord[]>(
        "/api/v1/attendance-intake/records",
        {
          params: {
            centre_id: centreId,
            state: state === "ALL" ? undefined : state,
          },
        },
      );
      return data;
    },
  });
}

export function useCreateAttendanceImport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: CsvImportInput) => {
      const form = new FormData();
      form.append("centre_id", body.centre_id);
      form.append("source_revision", body.source_revision);
      form.append("source_system", "attendance-csv");
      form.append("source_issuer", "attendance-csv");
      form.append("intent", "ATTENDANCE");
      form.append("file", body.file);
      const { data } = await api.post(
        "/api/v1/attendance-intake/batches",
        form,
        {
          headers: { "Content-Type": "multipart/form-data" },
        },
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.attendanceIntake.all });
    },
  });
}

export function useDecideAttendanceRecord() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      recordId,
      expectedRowVersion,
      decision,
      targetKind,
      targetId,
      reason,
    }: {
      recordId: string;
      expectedRowVersion: number;
      decision:
        "MATCHED" | "TEMPORARY_SUBJECT" | "NEEDS_INFORMATION" | "NOT_A_MATCH";
      targetKind?: "PERMANENT" | "TEMPORARY";
      targetId?: string;
      reason?: string;
    }) => {
      const { data } = await api.post(
        `/api/v1/attendance-intake/records/${recordId}/decision`,
        {
          expected_row_version: expectedRowVersion,
          decision,
          target_kind: targetKind,
          target_id: targetId,
          reason,
          idempotency_key: crypto.randomUUID(),
        },
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.attendanceIntake.all });
    },
  });
}

export function usePublishAttendanceRecord() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (recordId: string) => {
      const { data } = await api.post(
        `/api/v1/attendance-intake/records/${recordId}/publish`,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.attendanceIntake.all });
      qc.invalidateQueries({ queryKey: queryKeys.attendance.all });
    },
  });
}

export function useTransitionTemporaryCard() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      assignmentId,
      centreId,
      transition,
    }: {
      assignmentId: string;
      centreId: string;
      transition: "RETURN" | "REVOKE" | "EXPIRE";
    }) => {
      const { data } = await api.post(
        `/api/v1/attendance-intake/temporary-cards/${assignmentId}/transition`,
        {
          centre_id: centreId,
          transition,
          idempotency_key: crypto.randomUUID(),
        },
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.temporarySubjectsAll });
      qc.invalidateQueries({ queryKey: queryKeys.attendanceIntake.all });
    },
  });
}
