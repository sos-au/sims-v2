import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import api from "@/lib/api";
import type { TourEoiSettings } from "@/lib/api-types";
import { feedback } from "@/lib/feedback";
import { queryKeys } from "@/lib/query-keys";
import TourEoiSettingsPage from "./page";

const auth = vi.hoisted(() => vi.fn());
vi.mock("@/lib/hooks/use-current-user", () => ({ useCurrentUser: auth }));
vi.mock("@/lib/api", () => ({ default: { get: vi.fn(), put: vi.fn() } }));
vi.mock("@/lib/feedback", () => ({ feedback: { success: vi.fn() } }));
vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centres: [{ id: "c1", code: "MEL", name: "Melbourne", is_active: true }],
  }),
}));

const endpoint = "/api/v1/tour-eoi/settings";
const initial: TourEoiSettings = {
  revision: 0,
  api_url: "https://feed.example.org",
  has_api_key: true,
  location_centres: [
    { location: "melbourne", centre_code: "MEL" },
    { location: "sydney", centre_code: "SYD" },
  ],
  interval_minutes: 180,
  include_guests: false,
  sync_enabled: true,
  source: "deployment",
};
const saved: TourEoiSettings = { ...initial, source: "database", revision: 1 };
function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <TourEoiSettingsPage />
    </QueryClientProvider>,
  );
  return qc;
}
const change = (field: HTMLElement, value: string) =>
  fireEvent.change(field, { target: { value } });
const submit = () =>
  fireEvent.click(screen.getByRole("button", { name: "Save feed settings" }));
const fakeKey = "teoi_" + "x".repeat(32);

beforeEach(() => {
  auth.mockReturnValue({
    user: {
      is_national: true,
      roles: ["NATIONAL_ADMIN"],
      national_permissions: [],
    },
    isLoading: false,
    can: () => false,
  });
  vi.mocked(api.get).mockResolvedValue({ data: initial });
  vi.mocked(api.put).mockResolvedValue({ data: saved });
});
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

describe("Tour EOI feed settings", () => {
  it.each([
    [true, ["NATIONAL_VIEWER", "TOUR_PLANNER"]],
    [false, ["CENTRE_ADMIN"]],
  ])(
    "does not read or show credentials without national admin access",
    (is_national, roles) => {
      auth.mockReturnValue({
        user: {
          is_national,
          roles,
          national_permissions: ["tour_eoi.sync", "role.manage"],
        },
        isLoading: false,
      });
      show();
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Only a national administrator",
      );
      expect(api.get).not.toHaveBeenCalled();
      expect(screen.queryByLabelText(/API key/)).toBeNull();
    },
  );

  it("keeps a stored key on a blank edit and sends edited mappings in visible order", async () => {
    show();
    expect(await screen.findByLabelText("Replacement API key")).toHaveValue("");
    expect(api.get).toHaveBeenCalledWith(endpoint, {
      signal: expect.any(AbortSignal),
    });
    expect(
      screen.queryByRole("link", { name: "Open Tour EOIs" }),
    ).not.toBeInTheDocument();
    expect(screen.getByText(/Using deployment defaults/)).toBeVisible();
    change(screen.getByLabelText("Location 2"), "sydney-west");
    fireEvent.click(screen.getByRole("button", { name: "Move location 2 up" }));
    expect(screen.getByLabelText("Location 1")).toHaveValue("sydney-west");
    fireEvent.click(screen.getByLabelText("Include guest EOIs"));
    change(screen.getByLabelText("Sync interval (minutes)"), "45");
    submit();
    await waitFor(() =>
      expect(api.put).toHaveBeenCalledWith(endpoint, {
        expected_revision: 0,
        clear_api_key: false,
        api_url: initial.api_url,
        include_guests: true,
        sync_enabled: true,
        interval_minutes: 45,
        location_centres: [
          { location: "sydney-west", centre_code: "SYD" },
          { location: "melbourne", centre_code: "MEL" },
        ],
      }),
    );
    expect(await screen.findByText(/saved in SIMS/)).toBeVisible();
  });

  it("shows access denied if the server rejects the apparent national grant", async () => {
    vi.mocked(api.get).mockRejectedValue({ response: { status: 403 } });
    show();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Only a national administrator",
    );
    expect(screen.queryByLabelText("Feed URL")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Try again" }),
    ).not.toBeInTheDocument();
  });

  it("requires explicit reload after a stale save; a background read never advances the form revision", async () => {
    const newer = { ...saved, revision: 2, interval_minutes: 60 };
    vi.mocked(api.get)
      .mockResolvedValueOnce({ data: saved })
      .mockResolvedValue({ data: newer });
    vi.mocked(api.put)
      .mockRejectedValueOnce({ response: { status: 409 } })
      .mockResolvedValue({ data: { ...newer, revision: 3 } });
    const qc = show();
    change(await screen.findByLabelText("Sync interval (minutes)"), "120");
    change(screen.getByLabelText("Replacement API key"), fakeKey);
    await act(async () => {
      qc.setQueryData(queryKeys.tourEoiSettings, newer);
    });
    submit();
    expect(vi.mocked(api.put).mock.calls[0][1]).toMatchObject({
      expected_revision: 1,
      interval_minutes: 120,
    });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "discard your unsaved edits",
    );
    expect(
      screen.getByRole("button", { name: "Save feed settings" }),
    ).toBeDisabled();
    expect(screen.getByLabelText("Sync interval (minutes)")).toHaveValue(120);
    expect(api.get).toHaveBeenCalledTimes(1);
    expect(api.put).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Reload settings" }));
    await waitFor(() =>
      expect(screen.getByLabelText("Sync interval (minutes)")).toHaveValue(60),
    );
    expect(screen.getByLabelText("Replacement API key")).toHaveValue("");
    expect(screen.queryByRole("alert")).toBeNull();
    submit();
    expect(api.put).toHaveBeenCalledTimes(2);
    expect(vi.mocked(api.put).mock.calls[1][1]).toMatchObject({
      expected_revision: 2,
      interval_minutes: 60,
    });
    expect(vi.mocked(api.put).mock.calls[1][1]).not.toHaveProperty("api_key");
    await waitFor(() => expect(feedback.success).toHaveBeenCalled());
  });

  it("explains the first connection and shows an empty password on a fresh read after saving", async () => {
    auth.mockReturnValue({
      isLoading: false,
      user: { is_national: true, roles: ["NATIONAL_ADMIN"] },
      can: (p: string) => p === "tour_eoi.read",
    });
    vi.mocked(api.get)
      .mockResolvedValueOnce({
        data: {
          ...initial,
          api_url: "",
          has_api_key: false,
          sync_enabled: false,
        },
      })
      .mockResolvedValue({ data: saved });
    show();
    expect(await screen.findByLabelText("API key")).toHaveValue("");
    expect(screen.getByLabelText("Feed URL")).toHaveAttribute(
      "placeholder",
      "https://tour-eoi.azurewebsites.net",
    );
    expect(screen.getByText(/Saving does not fetch EOIs/)).toBeVisible();
    expect(
      screen.getByRole("link", { name: "Open Tour EOIs" }),
    ).toHaveAttribute("href", "/tour-eoi");
    change(screen.getByLabelText("Feed URL"), saved.api_url);
    change(screen.getByLabelText("API key"), fakeKey);
    submit();
    expect(await screen.findByLabelText("Replacement API key")).toHaveValue("");
    cleanup();
    show();
    expect(await screen.findByLabelText("Replacement API key")).toHaveValue("");
    expect(screen.getByLabelText("Feed URL")).toHaveValue(saved.api_url);
    expect(screen.getByText(/A key is stored/)).toBeVisible();
  });

  it("resets local fields even when saving returns the same redacted configuration", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: saved });
    show();
    const url = await screen.findByLabelText("Feed URL");
    change(url, saved.api_url + "/");
    change(screen.getByLabelText("Location 1"), "MELBOURNE");
    change(screen.getByLabelText("Replacement API key"), fakeKey);
    submit();
    await waitFor(() =>
      expect(screen.getByLabelText("Feed URL")).toHaveValue(saved.api_url),
    );
    expect(screen.getByLabelText("Location 1")).toHaveValue("melbourne");
    expect(screen.getByLabelText("Replacement API key")).toHaveValue("");
  });

  it("sends a replacement key only to the PUT, never to mutation/query caches or browser storage", async () => {
    const qc = show();
    const input = await screen.findByLabelText("Replacement API key");
    expect(input).toHaveAttribute("type", "password");
    change(input, fakeKey);
    submit();
    await waitFor(() => expect(feedback.success).toHaveBeenCalled());
    expect(api.put).toHaveBeenCalledWith(
      endpoint,
      expect.objectContaining({ api_key: fakeKey }),
    );
    expect(screen.getByLabelText("Replacement API key")).toHaveValue("");
    expect(qc.getMutationCache().getAll()).toHaveLength(0);
    expect(qc.getQueryData(queryKeys.tourEoiSettings)).toEqual(saved);
    expect(
      JSON.stringify(qc.getQueryData(queryKeys.tourEoiSettings)),
    ).not.toContain(fakeKey);
    expect(
      JSON.stringify(localStorage) + JSON.stringify(sessionStorage),
    ).not.toContain(fakeKey);
  });

  it("requires replacement or explicit clearing for changed URLs and switches scheduled sync off on clear", async () => {
    vi.mocked(api.put).mockResolvedValue({
      data: { ...saved, has_api_key: false, sync_enabled: false },
    });
    show();
    change(await screen.findByLabelText("Feed URL"), "https://new.example.org");
    submit();
    expect(screen.getByRole("alert")).toHaveTextContent("Enter a new key");
    expect(api.put).not.toHaveBeenCalled();
    fireEvent.click(screen.getByLabelText(/Remove saved key/));
    expect(screen.getByLabelText("Enable scheduled sync")).not.toBeChecked();
    submit();
    expect(api.put).toHaveBeenCalledWith(
      endpoint,
      expect.objectContaining({
        api_url: "https://new.example.org",
        clear_api_key: true,
        sync_enabled: false,
      }),
    );
    expect(vi.mocked(api.put).mock.calls[0][1]).not.toHaveProperty("api_key");
    expect(await screen.findByLabelText("API key")).toHaveValue("");
  });

  it("enforces the interval bounds, at least one mapping, and unique location names", async () => {
    show();
    const input = await screen.findByLabelText("Sync interval (minutes)");
    for (const value of ["14", "1441", "45.5"]) {
      change(input, value);
      expect(input).toBeInvalid();
      submit();
      expect(api.put).not.toHaveBeenCalled();
    }
    change(input, "1440");
    expect(input).toBeValid();
    change(screen.getByLabelText("Location 2"), "MELBOURNE");
    submit();
    expect(screen.getByRole("alert")).toHaveTextContent("only appear once");
    fireEvent.click(screen.getByRole("button", { name: "Remove location 2" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove location 1" }));
    submit();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "at least one tour location",
    );
    expect(api.put).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Add location" }));
    expect(screen.getByLabelText("Location 1")).toHaveValue("");
  });

  it("clears a submitted key and never echoes it when the save fails", async () => {
    vi.mocked(api.put).mockRejectedValue({
      response: { status: 422, data: { detail: fakeKey } },
    });
    const qc = show();
    change(await screen.findByLabelText("Replacement API key"), fakeKey);
    submit();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not save",
    );
    expect(screen.getByRole("alert")).not.toHaveTextContent(fakeKey);
    expect(screen.getByLabelText("Replacement API key")).toHaveValue("");
    expect(qc.getMutationCache().getAll()).toHaveLength(0);
    expect(qc.getQueryData(queryKeys.tourEoiSettings)).toEqual(initial);
  });

  it("never enables a scheduler without credentials and allows retry after a failed read", async () => {
    vi.mocked(api.get)
      .mockRejectedValueOnce(new Error("unavailable"))
      .mockResolvedValue({
        data: {
          ...initial,
          api_url: "",
          has_api_key: false,
          sync_enabled: false,
        },
      });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
    fireEvent.click(await screen.findByLabelText("Enable scheduled sync"));
    submit();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Enter a feed URL and API key",
    );
    expect(api.put).not.toHaveBeenCalled();
  });
});
