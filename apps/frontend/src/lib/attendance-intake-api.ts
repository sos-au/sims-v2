"use client";

import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { useRef } from "react";
import api from "@/lib/api";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";
import type {
  components,
  operations,
} from "../../../../packages/api-contracts/openapi-types";

type Schema<Name extends keyof components["schemas"]> =
  components["schemas"][Name];

export type IntakeRecord = Schema<"AttendanceIntakeRecordRead">;
export type IntakeState = Schema<"IntakeRecordState">;
export type ImportSummary = Schema<"ImportSummary">;
export type PeoplePage = Schema<"PeoplePage">;
export type PeopleTablePage = Schema<"PeopleTablePage">;
export type PersonSummary = Schema<"PersonSummaryRead">;
export type ImportAction = Schema<"AttendanceImportActionRead">;
export type SevadarCandidate = Schema<"CandidateRead">;
export type ActionResult = Schema<"ActionResult">;
export type AcceptClearItem = Schema<"AcceptClearItem">;
export type ImportBatch = Schema<"AttendanceImportBatchRead">;

export type ImportPeopleView = "review" | "contractor";

type RecordsQuery =
  operations["list_records_api_v1_attendance_intake_records_get"]["parameters"]["query"];
type PeopleTableQuery =
  operations["get_people_table_api_v1_attendance_intake_people_table_get"]["parameters"]["query"];
export type ImportPeopleTableFilters = Omit<
  PeopleTableQuery,
  "centre_id" | "limit" | "offset"
>;

export type ImportRecordFilters = Omit<
  RecordsQuery,
  "centre_id" | "limit" | "after_created_at" | "after_id"
>;

export type CsvImportInput = { centre_id: string; file: File };

export const ATTENDANCE_INTAKE_PAGE_SIZE = 100;
export const IMPORT_PEOPLE_PAGE_SIZE = 50;
export const PEOPLE_TABLE_PAGE_SIZE = 25;
export const SEVADAR_SEARCH_MIN_CHARS = 2;
const BASE = "/api/v1/attendance-intake";

type IntakeCursor = { created_at: string; id: string };

function refreshImport(qc: QueryClient, centreId: string) {
  const keys = queryKeys.attendanceIntake;
  return Promise.all([
    qc.invalidateQueries({ queryKey: keys.summary(centreId) }),
    qc.invalidateQueries({ queryKey: keys.peopleAll(centreId) }),
    qc.invalidateQueries({ queryKey: keys.peopleTableAll(centreId) }),
    qc.invalidateQueries({ queryKey: keys.recordsAll(centreId) }),
    qc.invalidateQueries({ queryKey: keys.actions(centreId) }),
    qc.invalidateQueries({ queryKey: keys.batches(centreId) }),
  ]);
}

export function useImportSummary(centreId: string | null) {
  return useQuery({
    queryKey: queryKeys.attendanceIntake.summary(centreId ?? ""),
    enabled: !!centreId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<ImportSummary>(`${BASE}/summary`, {
        params: { centre_id: centreId },
      });
      return data;
    },
  });
}

export function useImportPeople(
  centreId: string | null,
  view: ImportPeopleView,
  offset: number,
) {
  return useQuery({
    queryKey: queryKeys.attendanceIntake.people(centreId ?? "", view, offset),
    enabled: !!centreId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<PeoplePage>(`${BASE}/people`, {
        params: {
          centre_id: centreId,
          view,
          limit: IMPORT_PEOPLE_PAGE_SIZE,
          offset,
        },
      });
      return data;
    },
  });
}

/** One person's guided card, whichever view they belong to; null once they left the queue. */
export function useImportPerson(
  centreId: string | null,
  personKey: string | null,
) {
  return useQuery({
    queryKey: queryKeys.attendanceIntake.person(
      centreId ?? "",
      personKey ?? "",
    ),
    enabled: !!centreId && !!personKey,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<PeoplePage>(`${BASE}/people`, {
        params: { centre_id: centreId, person_key: personKey },
      });
      return data.items[0] ?? null;
    },
  });
}

export function useImportBatches(centreId: string | null) {
  return useQuery({
    queryKey: queryKeys.attendanceIntake.batches(centreId ?? ""),
    enabled: !!centreId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<ImportBatch[]>(`${BASE}/batches`, {
        params: { centre_id: centreId },
      });
      return data;
    },
  });
}

export function useImportPeopleTable(
  centreId: string | null,
  filters: ImportPeopleTableFilters,
  page: number,
) {
  return useQuery({
    queryKey: queryKeys.attendanceIntake.peopleTable(
      centreId ?? "",
      filters,
      page,
    ),
    enabled: !!centreId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<PeopleTablePage>(`${BASE}/people-table`, {
        params: {
          ...filters,
          centre_id: centreId,
          limit: PEOPLE_TABLE_PAGE_SIZE,
          offset: page * PEOPLE_TABLE_PAGE_SIZE,
        },
      });
      return data;
    },
  });
}

export function useImportRecords(
  centreId: string | null,
  filters: ImportRecordFilters,
) {
  const query = useInfiniteQuery({
    queryKey: queryKeys.attendanceIntake.records(centreId ?? "", filters),
    enabled: !!centreId,
    staleTime: CACHE_POLICY.operational,
    initialPageParam: null as IntakeCursor | null,
    queryFn: async ({ pageParam }) => {
      const { data } = await api.get<IntakeRecord[]>(`${BASE}/records`, {
        params: {
          ...filters,
          centre_id: centreId,
          limit: ATTENDANCE_INTAKE_PAGE_SIZE,
          after_created_at: pageParam?.created_at,
          after_id: pageParam?.id,
        },
      });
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

export function useImportActions(centreId: string | null) {
  return useQuery({
    queryKey: queryKeys.attendanceIntake.actions(centreId ?? ""),
    enabled: !!centreId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<ImportAction[]>(`${BASE}/actions`, {
        params: { centre_id: centreId },
      });
      return data;
    },
  });
}

export function useSevadarSearch(centreId: string | null, q: string) {
  const term = q.trim();
  return useQuery({
    queryKey: queryKeys.attendanceIntake.sevadarSearch(centreId ?? "", term),
    enabled: !!centreId && term.length >= SEVADAR_SEARCH_MIN_CHARS,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<SevadarCandidate[]>(
        `${BASE}/sevadar-search`,
        { params: { centre_id: centreId, q: term } },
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
      form.append("source_system", "attendance-csv");
      form.append("intent", "ATTENDANCE");
      form.append("file", body.file);
      const { data } = await api.post(`${BASE}/batches`, form, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      return data;
    },
    onSuccess: (_data, variables) => refreshImport(qc, variables.centre_id),
  });
}

type CentreBody = { centre_id: string };

// Every command body names its centre, so one factory covers them all.
function useCentreCommand<TBody extends CentreBody, TResult = ActionResult>(
  path: string,
) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: TBody) => {
      const { data } = await api.post<TResult>(`${BASE}${path}`, body);
      return data;
    },
    onSuccess: (_data, variables) => refreshImport(qc, variables.centre_id),
  });
}

type Body<Name extends keyof components["schemas"]> = Schema<Name>;

export function useRunMatching() {
  return useCentreCommand<
    Body<"AttendanceMatchingRunCommand">,
    Schema<"MatchingRunResult">
  >("/matching/run");
}

export function useMatchPerson() {
  return useCentreCommand<Body<"PersonMatchCommand">>("/people/match");
}

export function useUndoRecords() {
  return useCentreCommand<Body<"AttendanceUndoCommand">>("/records/undo");
}

export function useDeleteRecords() {
  return useCentreCommand<Body<"AttendanceDeleteCommand">>("/records/delete");
}

export function useRestoreRecords() {
  return useCentreCommand<Body<"AttendanceRestoreCommand">>("/records/restore");
}

export function useTagRecords() {
  return useCentreCommand<Body<"AttendanceTagCommand">>("/records/tag");
}

export function useApplyAcceptClear() {
  return useCentreCommand<Body<"AcceptClearApplyCommand">>(
    "/bulk/accept-clear/apply",
  );
}

export function useBulkAssign() {
  return useCentreCommand<Body<"BulkAssignCommand">>("/bulk/assign");
}

export function useBulkDelete() {
  return useCentreCommand<Body<"BulkDeleteCommand">>("/bulk/delete");
}

export function useBulkTag() {
  return useCentreCommand<Body<"BulkTagCommand">>("/bulk/tag");
}

// A preview reads only; it must not refresh or discard the operator's lists.
export function useAcceptClearPreview() {
  return useMutation({
    mutationFn: async (body: Body<"AcceptClearPreviewCommand">) => {
      const { data } = await api.post<AcceptClearItem[]>(
        `${BASE}/bulk/accept-clear/preview`,
        body,
      );
      return data;
    },
  });
}

export function useMatchRecord() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      recordId,
      body,
    }: {
      centreId: string;
      recordId: string;
      body: Body<"AttendanceMatchCommand">;
    }) => {
      const { data } = await api.post<ActionResult>(
        `${BASE}/records/${recordId}/match`,
        body,
      );
      return data;
    },
    onSuccess: (_data, variables) => refreshImport(qc, variables.centreId),
  });
}

export function useUndoImportAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      actionId,
    }: {
      centreId: string;
      actionId: string;
    }) => {
      const { data } = await api.post<ActionResult>(
        `${BASE}/actions/${actionId}/undo`,
      );
      return data;
    },
    onSuccess: (_data, variables) => refreshImport(qc, variables.centreId),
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
