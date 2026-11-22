import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor, cleanup } from "@testing-library/react";
import { vi, expect, it, afterEach } from "vitest";
import {
  useTourAllocation,
  useChangeTourAllocation,
} from "./tour-allocation-api";
import {
  useAllocationGuests,
  useMatchAllocationGuest,
  useGuestMatchOptions,
} from "./tour-allocation-guests-api";

const http = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  delete: vi.fn(),
}));
vi.mock("@/lib/api", () => ({ default: http }));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});
function provider() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
  };
}
it("keys and fetches the workspace by host and event, without retaining the previous roster", async () => {
  http.get
    .mockResolvedValueOnce({ data: { event_id: "e1" } })
    .mockReturnValueOnce(new Promise(() => {}));
  const { result, rerender } = renderHook(
    ({ host }: { host: "sydney" | "perth" }) =>
      useTourAllocation(host, host === "sydney" ? "e1" : "e2"),
    {
      wrapper: provider(),
      initialProps: { host: "sydney" } as { host: "sydney" | "perth" },
    },
  );
  await waitFor(() => expect(result.current.data?.event_id).toBe("e1"));
  rerender({ host: "perth" });
  expect(result.current.data).toBeUndefined();
  expect(http.get).toHaveBeenLastCalledWith(
    "/api/v1/tour-eoi/allocation/perth",
    expect.objectContaining({ params: { event_id: "e2" } }),
  );
});
it("sends all placement operations to the selected host/event and preserves revisions", async () => {
  const base = "/api/v1/tour-eoi/allocation/sydney/ev/assignments";
  const { result } = renderHook(() => useChangeTourAllocation("sydney", "ev"), {
    wrapper: provider(),
  });
  const fields = { target_id: "t", kind: "primary" as const, notes: "" };
  await result.current.mutateAsync({
    action: "create",
    body: { ...fields, submission_id: "sa" },
  });
  expect(http.post).toHaveBeenLastCalledWith(base, {
    ...fields,
    submission_id: "sa",
  });
  await result.current.mutateAsync({
    action: "bulk",
    body: { ...fields, submission_ids: ["sb", "sc"] },
  });
  expect(http.post).toHaveBeenLastCalledWith(base + "/bulk", {
    ...fields,
    submission_ids: ["sb", "sc"],
  });
  await result.current.mutateAsync({
    action: "update",
    id: "id",
    body: { ...fields, version: 2 },
  });
  expect(http.put).toHaveBeenLastCalledWith(base + "/id", {
    ...fields,
    version: 2,
  });
  await result.current.mutateAsync({ action: "delete", id: "id", version: 2 });
  expect(http.delete).toHaveBeenLastCalledWith(base + "/id", {
    params: { version: 2 },
  });
});
it("queries a centre-scoped guest queue, requires a search term and sends a revision on unlink", async () => {
  const base = "/api/v1/tour-eoi/allocation/sydney/guests";
  http.get.mockResolvedValue({ data: [] });
  renderHook(() => useAllocationGuests("sydney", "matched", 2), {
    wrapper: provider(),
  });
  expect(http.get).toHaveBeenCalledWith(
    base,
    expect.objectContaining({
      params: { status: "matched", offset: 40, limit: 20 },
    }),
  );
  const { rerender } = renderHook(
    ({ term }) => useGuestMatchOptions("sydney", "guest", term),
    { initialProps: { term: "" }, wrapper: provider() },
  );
  expect(http.get).toHaveBeenCalledTimes(1);
  rerender({ term: "123" });
  expect(http.get).toHaveBeenLastCalledWith(
    base + "/guest/people",
    expect.objectContaining({ params: { search: "123" } }),
  );
  const { result } = renderHook(() => useMatchAllocationGuest("sydney"), {
    wrapper: provider(),
  });
  await result.current.mutateAsync({
    guest: {
      id: "guest",
      guest_name: "A Guest",
      source_location: "canberra",
      source_centre_name: "Canberra",
      display_name: "Person",
      sevadar_id: "a",
      revision: "rev",
    },
    sevadarId: null,
  });
  expect(http.put).toHaveBeenCalledWith(base + "/guest/match", {
    sevadar_id: null,
    revision: "rev",
  });
});
