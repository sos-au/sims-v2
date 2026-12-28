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
export type SevadarSearch = Schema<"SevadarSearchRead">;
export type ActionResult = Schema<"ActionResult">;
export type AcceptClearItem = Schema<"AcceptClearItem">;
export type ImportBatch = Schema<"AttendanceImportBatchRead">;

export type ImportPeopleView = "review" | "contractor";

type RecordsQuery = NonNullable<
  operations["list_records_api_v1_attendance_intake_records_get"]["parameters"]["query"]
>;
type PeopleTableQuery = NonNullable<
  operations["get_people_table_api_v1_attendance_intake_people_table_get"]["parameters"]["query"]
>;
export type ImportPeopleTableFilters = Omit<
  PeopleTableQuery,
  "limit" | "offset"
>;

export type ImportRecordFilters = Omit<
  RecordsQuery,
  "limit" | "after_created_at" | "after_id"
>;

export type CsvImportInput = { file: File };

export const ATTENDANCE_INTAKE_PAGE_SIZE = 100;
export const IMPORT_PEOPLE_PAGE_SIZE = 50;
export const PEOPLE_TABLE_PAGE_SIZE = 25;
export const SEVADAR_SEARCH_MIN_CHARS = 2;
const BASE = "/api/v1/attendance-intake";

// Every import write can touch thousands of rows and outlast the shared client's 15 s
// limit; the server still finishes, so a client timeout reports a failure that did not happen.
const IMPORT_LONG_REQUEST_TIMEOUT_MS = 120_000;

type IntakeCursor = { created_at: string; id: string };

function refreshImport(qc: QueryClient) {
  const keys = queryKeys.attendanceIntake;
  return Promise.all([
    qc.invalidateQueries({ queryKey: keys.summary() }),
    qc.invalidateQueries({ queryKey: keys.peopleAll() }),
    qc.invalidateQueries({ queryKey: keys.peopleTableAll() }),
    qc.invalidateQueries({ queryKey: keys.recordsAll() }),
    qc.invalidateQueries({ queryKey: keys.actions() }),
    qc.invalidateQueries({ queryKey: keys.batches() }),
  ]);
}

export function useImportSummary() {
  return useQuery({
    queryKey: queryKeys.attendanceIntake.summary(),
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<ImportSummary>(`${BASE}/summary`);
      return data;
    },
  });
}

export function useImportPeople(
  view: ImportPeopleView,
  offset: number,
  dates: { event_from?: string; event_to?: string } = {},
) {
  return useQuery({
    queryKey: [...queryKeys.attendanceIntake.people(view, offset), dates],
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<PeoplePage>(`${BASE}/people`, {
        params: {
          view,
          limit: IMPORT_PEOPLE_PAGE_SIZE,
          offset,
          ...dates,
        },
      });
      return data;
    },
  });
}

/** One person's guided card, whichever view they belong to; null once they left the queue. */
export function useImportPerson(personKey: string | null) {
  return useQuery({
    queryKey: queryKeys.attendanceIntake.person(personKey ?? ""),
    enabled: !!personKey,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<PeoplePage>(`${BASE}/people`, {
        params: { person_key: personKey },
      });
      return data.items[0] ?? null;
    },
  });
}

export function useImportBatches() {
  return useQuery({
    queryKey: queryKeys.attendanceIntake.batches(),
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<ImportBatch[]>(`${BASE}/batches`);
      return data;
    },
  });
}

export function useImportPeopleTable(
  filters: ImportPeopleTableFilters,
  page: number,
) {
  return useQuery({
    queryKey: queryKeys.attendanceIntake.peopleTable(filters, page),
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<PeopleTablePage>(`${BASE}/people-table`, {
        params: {
          ...filters,
          limit: PEOPLE_TABLE_PAGE_SIZE,
          offset: page * PEOPLE_TABLE_PAGE_SIZE,
        },
      });
      return data;
    },
  });
}

export function useImportRecords(filters: ImportRecordFilters) {
  const query = useInfiniteQuery({
    queryKey: queryKeys.attendanceIntake.records(filters),
    staleTime: CACHE_POLICY.operational,
    initialPageParam: null as IntakeCursor | null,
    queryFn: async ({ pageParam }) => {
      const { data } = await api.get<IntakeRecord[]>(`${BASE}/records`, {
        params: {
          ...filters,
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

export function useImportActions() {
  return useQuery({
    queryKey: queryKeys.attendanceIntake.actions(),
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<ImportAction[]>(`${BASE}/actions`);
      return data;
    },
  });
}

export function useSevadarSearch(q: string) {
  const term = q.trim();
  return useQuery({
    queryKey: queryKeys.attendanceIntake.sevadarSearch(term),
    enabled: term.length >= SEVADAR_SEARCH_MIN_CHARS,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<SevadarSearch>(`${BASE}/sevadar-search`, {
        params: { q: term },
      });
      return data;
    },
  });
}

export function useCreateAttendanceImport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: CsvImportInput) => {
      const form = new FormData();
      form.append("source_system", "attendance-csv");
      form.append("intent", "ATTENDANCE");
      form.append("file", body.file);
      const { data } = await api.post(`${BASE}/batches`, form, {
        headers: { "Content-Type": "multipart/form-data" },
        timeout: IMPORT_LONG_REQUEST_TIMEOUT_MS,
      });
      return data;
    },
    onSuccess: () => refreshImport(qc),
  });
}

function useImportCommand<TBody, TResult = ActionResult>(path: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: TBody) => {
      const { data } = await api.post<TResult>(`${BASE}${path}`, body, {
        timeout: IMPORT_LONG_REQUEST_TIMEOUT_MS,
      });
      return data;
    },
    onSuccess: () => refreshImport(qc),
  });
}

type Body<Name extends keyof components["schemas"]> = Schema<Name>;

export function useRunMatching() {
  return useImportCommand<
    Body<"AttendanceMatchingRunCommand">,
    Schema<"MatchingRunResult">
  >("/matching/run");
}

export function useMatchPerson() {
  return useImportCommand<Body<"PersonMatchCommand">>("/people/match");
}

export function useUndoRecords() {
  return useImportCommand<Body<"AttendanceUndoCommand">>("/records/undo");
}

export function useDeleteRecords() {
  return useImportCommand<Body<"AttendanceDeleteCommand">>("/records/delete");
}

export function useRestoreRecords() {
  return useImportCommand<Body<"AttendanceRestoreCommand">>("/records/restore");
}

export function useTagRecords() {
  return useImportCommand<Body<"AttendanceTagCommand">>("/records/tag");
}

export function useApplyAcceptClear() {
  return useImportCommand<Body<"AcceptClearApplyCommand">>(
    "/bulk/accept-clear/apply",
  );
}

export function useBulkAssign() {
  return useImportCommand<Body<"BulkAssignCommand">>("/bulk/assign");
}

export function useBulkDelete() {
  return useImportCommand<Body<"BulkDeleteCommand">>("/bulk/delete");
}

export function useBulkTag() {
  return useImportCommand<Body<"BulkTagCommand">>("/bulk/tag");
}

// A preview reads only; it must not refresh or discard the operator's lists.
export function useAcceptClearPreview() {
  return useMutation({
    mutationFn: async () => {
      const { data } = await api.post<AcceptClearItem[]>(
        `${BASE}/bulk/accept-clear/preview`,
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
      recordId: string;
      body: Body<"AttendanceMatchCommand">;
    }) => {
      const { data } = await api.post<ActionResult>(
        `${BASE}/records/${recordId}/match`,
        body,
        { timeout: IMPORT_LONG_REQUEST_TIMEOUT_MS },
      );
      return data;
    },
    onSuccess: () => refreshImport(qc),
  });
}

export function useUndoImportAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ actionId }: { actionId: string }) => {
      const { data } = await api.post<ActionResult>(
        `${BASE}/actions/${actionId}/undo`,
        undefined,
        { timeout: IMPORT_LONG_REQUEST_TIMEOUT_MS },
      );
      return data;
    },
    onSuccess: () => refreshImport(qc),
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
