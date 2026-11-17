// @vitest-environment jsdom
import { createElement, type ReactNode } from "react";
import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import api from "@/lib/api";
import { queryKeys } from "@/lib/query-keys";
import * as hooks from "./attendance-intake-api";

vi.mock("@/lib/api", () => ({
  default: { get: vi.fn(), post: vi.fn() },
}));

const CENTRE = "centre-1";
const ROWS = [{ record_id: "r1", row_version: 1 }];

function setup() {
  const client = new QueryClient({
    defaultOptions: { mutations: { retry: false } },
  });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const wrapper = ({ children }: { children: ReactNode }) =>
    createElement(QueryClientProvider, { client }, children);
  return { invalidate, wrapper };
}

function invalidatedKeys(spy: ReturnType<typeof setup>["invalidate"]) {
  return spy.mock.calls.map((call) => call[0]?.queryKey);
}

const MUTATIONS: Array<[string, () => unknown, unknown]> = [
  ["useRunMatching", () => hooks.useRunMatching(), { centre_id: CENTRE }],
  [
    "useMatchPerson",
    () => hooks.useMatchPerson(),
    { centre_id: CENTRE, person_key: "p", rows: ROWS, target_id: "s1" },
  ],
  [
    "useMatchRecord",
    () => hooks.useMatchRecord(),
    {
      centreId: CENTRE,
      recordId: "r1",
      body: { expected_row_version: 1, target_id: "s1" },
    },
  ],
  [
    "useUndoRecords",
    () => hooks.useUndoRecords(),
    { centre_id: CENTRE, reason: "x", rows: ROWS },
  ],
  [
    "useDeleteRecords",
    () => hooks.useDeleteRecords(),
    { centre_id: CENTRE, reason_code: "OTHER", rows: ROWS },
  ],
  [
    "useRestoreRecords",
    () => hooks.useRestoreRecords(),
    { centre_id: CENTRE, rows: ROWS },
  ],
  [
    "useTagRecords",
    () => hooks.useTagRecords(),
    { centre_id: CENTRE, likely_contractor: true, record_ids: ["r1"] },
  ],
  [
    "useUndoImportAction",
    () => hooks.useUndoImportAction(),
    { centreId: CENTRE, actionId: "a1" },
  ],
  [
    "useApplyAcceptClear",
    () => hooks.useApplyAcceptClear(),
    { centre_id: CENTRE, items: [] },
  ],
  [
    "useBulkAssign",
    () => hooks.useBulkAssign(),
    { centre_id: CENTRE, rows: ROWS, target_id: "s1" },
  ],
  [
    "useBulkDelete",
    () => hooks.useBulkDelete(),
    { centre_id: CENTRE, reason_code: "OTHER", rows: ROWS },
  ],
  [
    "useBulkTag",
    () => hooks.useBulkTag(),
    { centre_id: CENTRE, likely_contractor: true, record_ids: ["r1"] },
  ],
  [
    "useCreateAttendanceImport",
    () => hooks.useCreateAttendanceImport(),
    { centre_id: CENTRE, file: new File(["a"], "a.csv") },
  ],
];

afterEach(() => vi.clearAllMocks());

describe("import mutations", () => {
  it.each(MUTATIONS)(
    "%s refreshes summary, people, records and actions",
    async (_name, useHook, input) => {
      vi.mocked(api.post).mockResolvedValue({ data: {} });
      const { invalidate, wrapper } = setup();
      const { result } = renderHook(
        () => useHook() as ReturnType<typeof hooks.useRunMatching>,
        { wrapper },
      );
      await act(async () => {
        await result.current.mutateAsync(input as never);
      });
      const keys = invalidatedKeys(invalidate);
      const k = queryKeys.attendanceIntake;
      expect(keys).toContainEqual(k.summary(CENTRE));
      expect(keys).toContainEqual(k.peopleAll(CENTRE));
      expect(keys).toContainEqual(k.recordsAll(CENTRE));
      expect(keys).toContainEqual(k.actions(CENTRE));
    },
  );

  it("preview does not change data", async () => {
    vi.mocked(api.post).mockResolvedValue({ data: [] });
    const { invalidate, wrapper } = setup();
    const { result } = renderHook(() => hooks.useAcceptClearPreview(), {
      wrapper,
    });
    await act(async () => {
      await result.current.mutateAsync({ centre_id: CENTRE });
    });
    expect(invalidate).not.toHaveBeenCalled();
  });

  it("upload sends no source_revision", async () => {
    vi.mocked(api.post).mockResolvedValue({ data: {} });
    const { wrapper } = setup();
    const { result } = renderHook(() => hooks.useCreateAttendanceImport(), {
      wrapper,
    });
    await act(async () => {
      await result.current.mutateAsync({
        centre_id: CENTRE,
        file: new File(["a"], "a.csv"),
      });
    });
    const form = vi.mocked(api.post).mock.calls[0][1] as FormData;
    expect(form.has("source_revision")).toBe(false);
    expect(form.get("centre_id")).toBe(CENTRE);
  });
});

describe("import queries", () => {
  it("people query sends view, limit and offset", async () => {
    vi.mocked(api.get).mockResolvedValue({
      data: { items: [], total: 0, truncated: false },
    });
    const { wrapper } = setup();
    const { result } = renderHook(
      () => hooks.useImportPeople(CENTRE, "review", 50),
      { wrapper },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(api.get).toHaveBeenCalledWith(
      "/api/v1/attendance-intake/people",
      expect.objectContaining({
        params: expect.objectContaining({
          centre_id: CENTRE,
          view: "review",
          offset: 50,
        }),
      }),
    );
  });

  it("people table sends the filters and the page offset", async () => {
    vi.mocked(api.get).mockResolvedValue({
      data: { items: [], total: 0, truncated: false },
    });
    const { wrapper } = setup();
    const { result } = renderHook(
      () => hooks.useImportPeopleTable(CENTRE, { search: "raj" }, 2),
      { wrapper },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(api.get).toHaveBeenCalledWith(
      "/api/v1/attendance-intake/people-table",
      expect.objectContaining({
        params: expect.objectContaining({
          centre_id: CENTRE,
          search: "raj",
          limit: 25,
          offset: 50,
        }),
      }),
    );
  });

  it("one person is read by person key", async () => {
    vi.mocked(api.get).mockResolvedValue({
      data: { items: [{ person_key: "pk-1" }], total: 1, truncated: false },
    });
    const { wrapper } = setup();
    const { result } = renderHook(() => hooks.useImportPerson(CENTRE, "pk-1"), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toEqual({ person_key: "pk-1" });
    expect(api.get).toHaveBeenCalledWith("/api/v1/attendance-intake/people", {
      params: { centre_id: CENTRE, person_key: "pk-1" },
    });
  });

  it("one person who left the queue reads as null", async () => {
    vi.mocked(api.get).mockResolvedValue({
      data: { items: [], total: 0, truncated: false },
    });
    const { wrapper } = setup();
    const { result } = renderHook(() => hooks.useImportPerson(CENTRE, "pk-1"), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toBeNull();
  });

  it("lists the centre's upload files", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: [] });
    const { wrapper } = setup();
    const { result } = renderHook(() => hooks.useImportBatches(CENTRE), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(api.get).toHaveBeenCalledWith("/api/v1/attendance-intake/batches", {
      params: { centre_id: CENTRE },
    });
  });

  it("sevadar search waits for two characters", async () => {
    const { wrapper } = setup();
    renderHook(() => hooks.useSevadarSearch(CENTRE, "a"), { wrapper });
    expect(api.get).not.toHaveBeenCalled();
  });
});
