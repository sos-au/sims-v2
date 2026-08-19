"use client";

import {
  useInfiniteQuery,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query";
import { useRef } from "react";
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
  | "REJECTED"
  | "SUPERSEDED"
  | "WITHDRAWN";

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
  created_at: string;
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

export const ATTENDANCE_INTAKE_PAGE_SIZE = 100;
type IntakeCursor = { created_at: string; id: string };

export function useAttendanceIntakeRecords(
  centreId: string | null,
  state: IntakeState | "ALL",
  search: string,
) {
  const query = useInfiniteQuery({
    queryKey: queryKeys.attendanceIntake.records(centreId ?? "", state, search),
    enabled: !!centreId,
    staleTime: CACHE_POLICY.operational,
    initialPageParam: null as IntakeCursor | null,
    queryFn: async ({ pageParam }) => {
      const { data } = await api.get<IntakeRecord[]>(
        "/api/v1/attendance-intake/records",
        {
          params: {
            centre_id: centreId,
            state: state === "ALL" ? undefined : state,
            search: search || undefined,
            limit: ATTENDANCE_INTAKE_PAGE_SIZE,
            after_created_at: pageParam?.created_at,
            after_id: pageParam?.id,
          },
        },
      );
      return data;
    },
    getNextPageParam: (lastPage) =>
      lastPage.length === ATTENDANCE_INTAKE_PAGE_SIZE
        ? {
            created_at: lastPage[lastPage.length - 1].created_at,
            id: lastPage[lastPage.length - 1].id,
          }
        : undefined,
  });

  return {
    ...query,
    data: query.data?.pages.flatMap((page) => page) ?? [],
  };
}

export function useCreateAttendanceImport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: CsvImportInput) => {
      const form = new FormData();
      form.append("centre_id", body.centre_id);
      form.append("source_revision", body.source_revision);
      form.append("source_system", "attendance-csv");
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
      qc.resetQueries({ queryKey: queryKeys.attendanceIntake.all });
    },
  });
}

export function useDecideAttendanceRecord() {
  const qc = useQueryClient();
  const commands = useRef(
    new Map<
      string,
      {
        idempotencyKey: string;
        expectedRowVersion: number;
        decision: string;
        targetKind?: "PERMANENT" | "TEMPORARY";
        targetId?: string;
        reason?: string;
      }
    >(),
  );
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
        | "MATCHED"
        | "TEMPORARY_SUBJECT"
        | "NEEDS_INFORMATION"
        | "NOT_A_MATCH"
        | "REJECTED"
        | "UNDO";
      targetKind?: "PERMANENT" | "TEMPORARY";
      targetId?: string;
      reason?: string;
    }) => {
      const key = `${recordId}:${expectedRowVersion}:${decision}:${targetId ?? ""}:${reason ?? ""}`;
      const command = commands.current.get(key) ?? {
        idempotencyKey: crypto.randomUUID(),
        expectedRowVersion,
        decision,
        targetKind,
        targetId,
        reason,
      };
      commands.current.set(key, command);
      const { data } = await api.post(
        `/api/v1/attendance-intake/records/${recordId}/decision`,
        {
          expected_row_version: command.expectedRowVersion,
          decision: command.decision,
          target_kind: command.targetKind,
          target_id: command.targetId,
          reason: command.reason,
          idempotency_key: command.idempotencyKey,
        },
      );
      return data;
    },
    onSuccess: async (_data, variables) => {
      commands.current.delete(
        `${variables.recordId}:${variables.expectedRowVersion}:${variables.decision}:${variables.targetId ?? ""}:${variables.reason ?? ""}`,
      );
      await Promise.all([
        qc.resetQueries({ queryKey: queryKeys.attendanceIntake.all }),
        qc.invalidateQueries({ queryKey: queryKeys.temporarySubjectsAll }),
      ]);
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
    onSuccess: async () => {
      await Promise.all([
        qc.resetQueries({ queryKey: queryKeys.attendanceIntake.all }),
        qc.invalidateQueries({ queryKey: queryKeys.attendance.all }),
        qc.invalidateQueries({ queryKey: queryKeys.attendance.dashboardAll }),
        qc.invalidateQueries({ queryKey: queryKeys.attendance.todayAll }),
      ]);
    },
  });
}

export function useTransitionTemporaryCard() {
  const qc = useQueryClient();
  const idempotencyKeys = useRef(new Map<string, string>());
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
      const key = `${assignmentId}:${transition}`;
      const idempotencyKey =
        idempotencyKeys.current.get(key) ?? crypto.randomUUID();
      idempotencyKeys.current.set(key, idempotencyKey);
      const { data } = await api.post(
        `/api/v1/attendance-intake/temporary-cards/${assignmentId}/transition`,
        {
          centre_id: centreId,
          transition,
          idempotency_key: idempotencyKey,
        },
      );
      return data;
    },
    onSuccess: async (_data, variables) => {
      idempotencyKeys.current.delete(
        `${variables.assignmentId}:${variables.transition}`,
      );
      await Promise.all([
        qc.invalidateQueries({ queryKey: queryKeys.temporarySubjectsAll }),
        qc.resetQueries({ queryKey: queryKeys.attendanceIntake.all }),
      ]);
    },
  });
}
