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
  ["useRunMatching", () => hooks.useRunMatching(), {}],
  [
    "useMatchPerson",
    () => hooks.useMatchPerson(),
    { person_key: "p", rows: ROWS, target_id: "s1" },
  ],
  [
    "useMatchRecord",
    () => hooks.useMatchRecord(),
    {
      recordId: "r1",
      body: { expected_row_version: 1, target_id: "s1" },
    },
  ],
  ["useUndoRecords", () => hooks.useUndoRecords(), { reason: "x", rows: ROWS }],
  [
    "useDeleteRecords",
    () => hooks.useDeleteRecords(),
    { reason_code: "OTHER", rows: ROWS },
  ],
  ["useRestoreRecords", () => hooks.useRestoreRecords(), { rows: ROWS }],
  [
    "useTagRecords",
    () => hooks.useTagRecords(),
    { likely_contractor: true, record_ids: ["r1"] },
  ],
  [
    "useUndoImportAction",
    () => hooks.useUndoImportAction(),
    { actionId: "a1" },
  ],
  ["useApplyAcceptClear", () => hooks.useApplyAcceptClear(), { items: [] }],
  [
    "useBulkAssign",
    () => hooks.useBulkAssign(),
    { rows: ROWS, target_id: "s1" },
  ],
  [
    "useBulkDelete",
    () => hooks.useBulkDelete(),
    { reason_code: "OTHER", rows: ROWS },
  ],
  [
    "useBulkTag",
    () => hooks.useBulkTag(),
    { likely_contractor: true, record_ids: ["r1"] },
  ],
  [
    "useCreateAttendanceImport",
    () => hooks.useCreateAttendanceImport(),
    { file: new File(["a"], "a.csv") },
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
      expect(keys).toContainEqual(k.summary());
      expect(keys).toContainEqual(k.peopleAll());
      expect(keys).toContainEqual(k.recordsAll());
      expect(keys).toContainEqual(k.actions());
    },
  );

  it("preview does not change data", async () => {
    vi.mocked(api.post).mockResolvedValue({ data: [] });
    const { invalidate, wrapper } = setup();
    const { result } = renderHook(() => hooks.useAcceptClearPreview(), {
      wrapper,
    });
    await act(async () => {
      await result.current.mutateAsync();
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
        file: new File(["a"], "a.csv"),
      });
    });
    const form = vi.mocked(api.post).mock.calls[0][1] as FormData;
    expect(form.has("source_revision")).toBe(false);
    expect(form.has("centre_id")).toBe(false);
  });
});

describe("request timeouts", () => {
  const LONG = [
    "useRunMatching",
    "useApplyAcceptClear",
    "useBulkAssign",
    "useBulkDelete",
    "useBulkTag",
  ];

  it.each(MUTATIONS.filter(([name]) => LONG.includes(name)))(
    "%s waits two minutes",
    async (_name, useHook, input) => {
      vi.mocked(api.post).mockResolvedValue({ data: {} });
      const { wrapper } = setup();
      const { result } = renderHook(
        () => useHook() as ReturnType<typeof hooks.useRunMatching>,
        { wrapper },
      );
      await act(async () => {
        await result.current.mutateAsync(input as never);
      });
      expect(vi.mocked(api.post).mock.calls[0][2]).toMatchObject({
        timeout: 120000,
      });
    },
  );

  it("upload waits two minutes", async () => {
    vi.mocked(api.post).mockResolvedValue({ data: {} });
    const { wrapper } = setup();
    const { result } = renderHook(() => hooks.useCreateAttendanceImport(), {
      wrapper,
    });
    await act(async () => {
      await result.current.mutateAsync({ file: new File(["a"], "a.csv") });
    });
    expect(vi.mocked(api.post).mock.calls[0][2]).toMatchObject({
      timeout: 120000,
    });
  });

  it("matching one person keeps the default timeout", async () => {
    vi.mocked(api.post).mockResolvedValue({ data: {} });
    const { wrapper } = setup();
    const { result } = renderHook(() => hooks.useMatchPerson(), { wrapper });
    await act(async () => {
      await result.current.mutateAsync({
        person_key: "p",
        rows: ROWS,
        target_id: "s1",
      } as never);
    });
    expect(vi.mocked(api.post).mock.calls[0][2]).toBeUndefined();
  });
});

describe("temporary cards", () => {
  it("transition sends the transition, its key and the centre", async () => {
    vi.mocked(api.post).mockResolvedValue({ data: {} });
    const { wrapper } = setup();
    const { result } = renderHook(() => hooks.useTransitionTemporaryCard(), {
      wrapper,
    });
    await act(async () => {
      await result.current.mutateAsync({
        assignmentId: "as-1",
        centreId: "c-1",
        transition: "RETURN",
      });
    });
    expect(api.post).toHaveBeenCalledWith(
      "/api/v1/attendance-intake/temporary-cards/as-1/transition",
      {
        centre_id: "c-1",
        transition: "RETURN",
        idempotency_key: expect.any(String),
      },
    );
  });
});

describe("import queries", () => {
  it("no query sends a centre", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: [] });
    const { wrapper } = setup();
    renderHook(
      () => ({
        summary: hooks.useImportSummary(),
        batches: hooks.useImportBatches(),
        actions: hooks.useImportActions(),
        search: hooks.useSevadarSearch("raj"),
        records: hooks.useImportRecords({}),
      }),
      { wrapper },
    );
    await waitFor(() => expect(api.get).toHaveBeenCalledTimes(5));
    const sent = vi
      .mocked(api.get)
      .mock.calls.map((call) => JSON.stringify(call[1] ?? {}));
    expect(sent.some((text) => text.includes("centre_id"))).toBe(false);
  });

  it("people query sends view, limit and offset", async () => {
    vi.mocked(api.get).mockResolvedValue({
      data: { items: [], total: 0, truncated: false },
    });
    const { wrapper } = setup();
    const { result } = renderHook(() => hooks.useImportPeople("review", 50), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(api.get).toHaveBeenCalledWith(
      "/api/v1/attendance-intake/people",
      expect.objectContaining({
        params: expect.objectContaining({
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
      () => hooks.useImportPeopleTable({ search: "raj" }, 2),
      { wrapper },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(api.get).toHaveBeenCalledWith(
      "/api/v1/attendance-intake/people-table",
      expect.objectContaining({
        params: expect.objectContaining({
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
    const { result } = renderHook(() => hooks.useImportPerson("pk-1"), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toEqual({ person_key: "pk-1" });
    expect(api.get).toHaveBeenCalledWith("/api/v1/attendance-intake/people", {
      params: { person_key: "pk-1" },
    });
  });

  it("one person who left the queue reads as null", async () => {
    vi.mocked(api.get).mockResolvedValue({
      data: { items: [], total: 0, truncated: false },
    });
    const { wrapper } = setup();
    const { result } = renderHook(() => hooks.useImportPerson("pk-1"), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toBeNull();
  });

  it("lists the centre's upload files", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: [] });
    const { wrapper } = setup();
    const { result } = renderHook(() => hooks.useImportBatches(), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(api.get).toHaveBeenCalledWith("/api/v1/attendance-intake/batches");
  });

  it("sevadar search waits for two characters", async () => {
    const { wrapper } = setup();
    renderHook(() => hooks.useSevadarSearch("a"), { wrapper });
    expect(api.get).not.toHaveBeenCalled();
  });
});
