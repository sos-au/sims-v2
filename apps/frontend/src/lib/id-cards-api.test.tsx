import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import axios, { type AxiosRequestConfig } from "axios";
import api from "@/lib/api";
import {
  downloadBadgyPackage,
  downloadPaperPrintPdf,
  useCardHistory,
  useIdCards,
  useIssueNewCard,
  useBulkTransitionIdCards,
  useReinstateCard,
  useTransitionIdCard,
} from "@/lib/id-cards-api";
import { useResetQrCode, useUndoQrReset } from "@/lib/people-api";
import { queryKeys } from "@/lib/query-keys";

vi.mock("@/lib/api", () => ({
  default: { get: vi.fn(), post: vi.fn() },
  fileUrl: vi.fn(),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({ centreId: "centre-1" }),
}));

const get = vi.mocked(api.get);
const post = vi.mocked(api.post);

afterEach(() => {
  vi.clearAllMocks();
});

function setup<T>(useHook: () => T) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const utils = renderHook(useHook, {
    wrapper: ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
  const invalidatedKeys = () =>
    invalidate.mock.calls.map((call) => call[0]?.queryKey);
  return { ...utils, client, invalidatedKeys };
}

const serverError = (detail: string) =>
  Object.assign(new Error("Request failed with status code 409"), {
    isAxiosError: true,
    response: { status: 409, data: { detail } },
  });

describe("useCardHistory", () => {
  it("GETs the history for one sevadar", async () => {
    const history = {
      time_zone: "Australia/Sydney",
      counts: {},
      items: [],
      reset_qr_blocked_reason: null,
      undo_qr_reset_blocked_reason: null,
    };
    get.mockResolvedValue({ data: history });
    const { result } = setup(() => useCardHistory("sev-1"));

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(get).toHaveBeenCalledWith("/api/v1/id-cards/history", {
      params: { sevadar_id: "sev-1" },
    });
    expect(result.current.data).toEqual(history);
  });

  it("does not fetch without a sevadar", () => {
    setup(() => useCardHistory(null));
    expect(get).not.toHaveBeenCalled();
  });
});

describe("useIdCards status filter", () => {
  it("sends each selected status as a repeated query parameter", async () => {
    get.mockResolvedValue({ data: { items: [], total: 0 } });
    const { result } = setup(() =>
      useIdCards({ centreId: "c1", statuses: ["PRINTED", "ACTIVE"] }),
    );

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    const config = get.mock.calls[0][1] as AxiosRequestConfig;
    expect(config.params.status).toEqual(["PRINTED", "ACTIVE"]);
    const uri = axios.getUri({ url: "/api/v1/id-cards", ...config });
    expect(uri).toContain("status=PRINTED&status=ACTIVE");
    expect(uri).not.toContain("status[]");
    expect(uri).not.toContain("statuses");
  });
});

describe("useTransitionIdCard", () => {
  it("invalidates the sevadar's card history", async () => {
    post.mockResolvedValue({ data: { id: "card-1", sevadar_id: "sev-1" } });
    const { result, invalidatedKeys } = setup(() =>
      useTransitionIdCard("card-1"),
    );

    await result.current.mutateAsync({ to_status: "ACTIVE" });

    expect(invalidatedKeys()).toContainEqual(
      queryKeys.idCards.history("sev-1"),
    );
  });

  it("passes print_format and reprint reasons through unchanged", async () => {
    post.mockResolvedValue({ data: { id: "card-1", sevadar_id: "sev-1" } });
    const { result } = setup(() => useTransitionIdCard("card-1"));
    const body = {
      to_status: "PRINTED" as const,
      print_format: "PDF" as const,
      reprint_reason_code: "DAMAGED" as const,
      reprint_reason: "Torn corner",
    };

    await result.current.mutateAsync(body);

    expect(post).toHaveBeenCalledWith(
      "/api/v1/id-cards/card-1/transition",
      body,
    );
  });
});

describe("useBulkTransitionIdCards", () => {
  it("invalidates every card history", async () => {
    post.mockResolvedValue({ data: {} });
    const { result, invalidatedKeys } = setup(() => useBulkTransitionIdCards());

    await result.current.mutateAsync({
      card_ids: ["card-1"],
      to_status: "ACTIVE",
    } as never);

    expect(invalidatedKeys()).toContainEqual(queryKeys.idCards.historyAll);
  });
});

describe.each([
  ["useReinstateCard", useReinstateCard, "reinstate"],
  ["useIssueNewCard", useIssueNewCard, "issue-new"],
])("%s", (_name, useHook, path) => {
  it("POSTs the reason and invalidates card, history and profile caches", async () => {
    post.mockResolvedValue({ data: { id: "card-1", sevadar_id: "sev-1" } });
    const { result, invalidatedKeys } = setup(() => useHook("card-1"));

    await result.current.mutateAsync({ reason: "Found at the gate" });

    expect(post).toHaveBeenCalledWith(`/api/v1/id-cards/card-1/${path}`, {
      reason: "Found at the gate",
    });
    const keys = invalidatedKeys();
    expect(keys).toContainEqual(queryKeys.idCards.all);
    expect(keys).toContainEqual(queryKeys.idCards.detail("card-1"));
    expect(keys).toContainEqual(queryKeys.idCards.history("sev-1"));
    expect(keys).toContainEqual(queryKeys.sevadar("sev-1"));
  });

  it("hands the server's detail text to the caller unchanged", async () => {
    const detail =
      "Reinstate card cannot be completed because Jane Smith (card 36914) is not Revoked. Check the card status, then try again.";
    post.mockRejectedValue(serverError(detail));
    const { result } = setup(() => useHook("card-1"));

    await expect(
      result.current.mutateAsync({ reason: "x" }),
    ).rejects.toMatchObject({ response: { data: { detail } } });
  });
});

describe("useIssueNewCard cache", () => {
  it("stores the new card under its own id and leaves the old card alone", async () => {
    post.mockResolvedValue({ data: { id: "card-new", sevadar_id: "sev-1" } });
    const { result, client } = setup(() => useIssueNewCard("card-old"));
    const oldCard = { id: "card-old", sevadar_id: "sev-1" };
    client.setQueryData(queryKeys.idCards.detail("card-old"), oldCard);

    await result.current.mutateAsync({ reason: "Card lost" });

    expect(client.getQueryData(queryKeys.idCards.detail("card-new"))).toEqual({
      id: "card-new",
      sevadar_id: "sev-1",
    });
    expect(client.getQueryData(queryKeys.idCards.detail("card-old"))).toEqual(
      oldCard,
    );
  });
});

describe("useResetQrCode", () => {
  it("POSTs reason_code and reason, then invalidates the card caches", async () => {
    post.mockResolvedValue({
      data: { id: "sev-1", qr_credential_id: null },
    });
    const { result, invalidatedKeys } = setup(() => useResetQrCode("sev-1"));
    const body = { reason_code: "CARD_LOST" as const, reason: "Lost on bus" };

    await result.current.mutateAsync(body);

    expect(post).toHaveBeenCalledWith(
      "/api/v1/sevadars/sev-1/qr-code/regenerate",
      body,
    );
    const keys = invalidatedKeys();
    expect(keys).toContainEqual(queryKeys.idCards.all);
    expect(keys).toContainEqual(queryKeys.idCards.detailAll);
    expect(keys).toContainEqual(queryKeys.idCards.history("sev-1"));
    expect(keys).toContainEqual(queryKeys.sevadar("sev-1"));
  });

  it("hands the server's detail text to the caller unchanged", async () => {
    const detail = "Reset QR code cannot be completed because of a reason.";
    post.mockRejectedValue(serverError(detail));
    const { result } = setup(() => useResetQrCode("sev-1"));

    await expect(
      result.current.mutateAsync({ reason_code: "OTHER", reason: "x" }),
    ).rejects.toMatchObject({ response: { data: { detail } } });
  });
});

describe("useUndoQrReset", () => {
  it("POSTs confirm_cancel_printed, then invalidates the card caches", async () => {
    post.mockResolvedValue({
      data: { id: "sev-1", qr_credential_id: null },
    });
    const { result, invalidatedKeys } = setup(() => useUndoQrReset("sev-1"));

    await result.current.mutateAsync({ confirm_cancel_printed: true });

    expect(post).toHaveBeenCalledWith("/api/v1/sevadars/sev-1/qr-code/revert", {
      confirm_cancel_printed: true,
    });
    const keys = invalidatedKeys();
    expect(keys).toContainEqual(queryKeys.idCards.all);
    expect(keys).toContainEqual(queryKeys.idCards.detailAll);
    expect(keys).toContainEqual(queryKeys.idCards.history("sev-1"));
    expect(keys).toContainEqual(queryKeys.sevadar("sev-1"));
  });

  it("hands the server's detail text to the caller unchanged", async () => {
    const detail = "Undo QR reset cannot be completed because of a reason.";
    post.mockRejectedValue(serverError(detail));
    const { result } = setup(() => useUndoQrReset("sev-1"));

    await expect(
      result.current.mutateAsync({ confirm_cancel_printed: false }),
    ).rejects.toMatchObject({ response: { data: { detail } } });
  });
});

describe("card caches after a change on the entry page", () => {
  it("shows the new state of the card, its QR and the profile after a bulk change", async () => {
    post.mockResolvedValue({
      data: {
        items: [{ id: "card-1", sevadar_id: "sev-1", status: "PRINTED" }],
      },
    });
    const { result, client } = setup(() => useBulkTransitionIdCards());
    client.setQueryData(queryKeys.idCards.detail("card-1"), {
      id: "card-1",
      sevadar_id: "sev-1",
      status: "DRAFT",
    });
    client.setQueryData(queryKeys.idCards.qrImage("card-1"), "old image");
    client.setQueryData(queryKeys.sevadar("sev-1"), { id: "sev-1" });

    await result.current.mutateAsync({
      card_ids: ["card-1"],
      to_status: "PRINTED",
      print_format: "PDF",
    });

    expect(client.getQueryData(queryKeys.idCards.detail("card-1"))).toEqual({
      id: "card-1",
      sevadar_id: "sev-1",
      status: "PRINTED",
    });
    for (const key of [
      queryKeys.idCards.detail("card-1"),
      queryKeys.idCards.qrImage("card-1"),
      queryKeys.sevadar("sev-1"),
    ]) {
      expect(client.getQueryState(key)?.isInvalidated).toBe(true);
    }
  });
});

describe("QR codes in the browser", () => {
  it("keeps no QR code in the query cache after a reset", async () => {
    post.mockResolvedValue({
      data: { id: "sev-1", qr_credential_id: "cred-2" },
    });
    const { result, client } = setup(() => useResetQrCode("sev-1"));
    client.setQueryData(queryKeys.sevadar("sev-1"), {
      id: "sev-1",
      qr_code: "old-secret-code",
      qr_credential_id: "cred-1",
    });

    await result.current.mutateAsync({ reason_code: "CARD_LOST" });

    const cached = client
      .getQueryCache()
      .findAll()
      .map((query) => query.state.data);
    expect(JSON.stringify(cached)).not.toContain("old-secret-code");
  });
});

describe("useUndoQrReset refusal", () => {
  it("refreshes the card caches so the dialog can show the newest warning", async () => {
    post.mockRejectedValue(serverError("Undo QR reset cannot be completed."));
    const { result, client } = setup(() => useUndoQrReset("sev-1"));
    client.setQueryData(queryKeys.idCards.history("sev-1"), { items: [] });

    await expect(
      result.current.mutateAsync({ confirm_cancel_printed: false }),
    ).rejects.toBeTruthy();

    expect(
      client.getQueryState(queryKeys.idCards.history("sev-1"))?.isInvalidated,
    ).toBe(true);
  });
});

describe("print downloads without an answer", () => {
  it.each([
    [downloadPaperPrintPdf, "Print as PDF"],
    [downloadBadgyPackage, "Print for Badgy"],
  ])("names the action and the fix", async (download, action) => {
    post.mockRejectedValue(
      Object.assign(new Error("Network Error"), { isAxiosError: true }),
    );

    await expect(
      download({
        centre_id: "centre-1",
        sevadar_ids: ["sev-1"],
        require_photo: true,
      }),
    ).rejects.toThrow(
      `${action} cannot be completed because the server did not answer. Check the connection, then try again.`,
    );
  });
});
