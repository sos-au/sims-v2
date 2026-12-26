import * as React from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import api from "@/lib/api";
import { TodaysCountView } from "./todays-count-view";

vi.mock("@/lib/api", () => ({
  default: { get: vi.fn() },
}));

const COUNTS = {
  on_site_now: 42,
  checked_in_today: 118,
  as_of: "2026-12-24T10:30:00+11:00",
};

// Differs from COUNTS, so a test can tell which reply the cards came from.
const OPEN_COUNTS = {
  on_site_now: 40,
  checked_in_today: 119,
  as_of: "2026-12-24T10:31:00+11:00",
};

const SLOTS = [
  {
    slot_start: "2026-12-24T09:30:00+11:00",
    slot_end: "2026-12-24T10:00:00+11:00",
    check_ins: 50,
    check_outs: 5,
    currently_on_site: 45,
    checked_in_so_far: 50,
    in_progress: false,
  },
  {
    slot_start: "2026-12-24T10:00:00+11:00",
    slot_end: "2026-12-24T10:30:00+11:00",
    check_ins: 55,
    check_outs: 40,
    currently_on_site: 60,
    checked_in_so_far: 100,
    in_progress: false,
  },
  {
    slot_start: "2026-12-24T10:30:00+11:00",
    slot_end: "2026-12-24T11:00:00+11:00",
    check_ins: 20,
    check_outs: 38,
    currently_on_site: 42,
    checked_in_so_far: 118,
    in_progress: true,
  },
];

function me(permissions: string[]) {
  return {
    id: "u1",
    username: "count.user",
    first_name: "Count",
    last_name: "User",
    roles: ["CUSTOM_COUNT"],
    permissions,
    is_national: false,
    national_permissions: [],
    permissions_by_centre: { "c-db": permissions },
    centre_ids: ["c-db"],
    database_centre_id: "c-db",
  };
}

function httpError(status: number) {
  return Object.assign(new Error(`status ${status}`), {
    isAxiosError: true,
    response: { status, data: {} },
  });
}

type Reply = unknown | (() => unknown);

function serve(routes: Record<string, Reply>) {
  vi.mocked(api.get).mockImplementation(async (url: string, config?) => {
    const reply = routes[url];
    if (reply === undefined) throw new Error(`unexpected ${url}`);
    const value =
      typeof reply === "function"
        ? (reply as (c?: unknown) => unknown)(config)
        : reply;
    if (value instanceof Error) throw value;
    return { data: value };
  });
}

function calls(url: string) {
  return vi.mocked(api.get).mock.calls.filter(([called]) => called === url);
}

function renderView(hasSession: boolean) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <TodaysCountView hasSession={hasSession} />
    </QueryClientProvider>,
  );
}

async function expectCards(onSite: string, today: string) {
  const onSiteCell = await screen.findByRole("group", { name: "On site now" });
  expect(within(onSiteCell).getByText(onSite)).toBeVisible();
  const todayCell = screen.getByRole("group", { name: "Checked in today" });
  expect(within(todayCell).getByText(today)).toBeVisible();
}

// The count waits for the signed-in user: one try and the one retry that
// useCurrentUser sets, a second apart.
async function waitForUserRetry() {
  await waitFor(() => expect(calls("/api/v1/users/me")).toHaveLength(2), {
    timeout: 3_000,
  });
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe("TodaysCountView", () => {
  it("shows the cards with no session and never asks who is signed in", async () => {
    serve({ "/api/v1/todays-count": COUNTS });
    renderView(false);

    await expectCards("42", "118");
    expect(screen.getByText("Updated 10:30 am")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Back to SIMS" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Breakdown" })).toBeNull();
    expect(calls("/api/v1/users/me")).toHaveLength(0);
  });

  it("gives a signed-in user without the breakdown the cards and Back to SIMS", async () => {
    serve({
      "/api/v1/todays-count": COUNTS,
      "/api/v1/users/me": me(["sangat.read"]),
    });
    renderView(true);

    await expectCards("42", "118");
    const back = await screen.findByRole("link", { name: "Back to SIMS" });
    expect(back.getAttribute("href")).toBe("/sangat");
    expect(screen.queryByRole("heading", { name: "Breakdown" })).toBeNull();
    expect(calls("/api/v1/todays-count/breakdown")).toHaveLength(0);
  });

  it("sends a breakdown-only user back to Settings", async () => {
    serve({
      "/api/v1/todays-count": COUNTS,
      "/api/v1/users/me": me(["todays_count.breakdown"]),
      "/api/v1/todays-count/breakdown": {
        ...COUNTS,
        slot_minutes: 30,
        slots: SLOTS,
      },
    });
    renderView(true);

    const back = await screen.findByRole("link", { name: "Back to SIMS" });
    expect(back.getAttribute("href")).toBe("/settings");
  });

  it("shows the chart and the table to a breakdown holder", async () => {
    serve({
      "/api/v1/todays-count": COUNTS,
      "/api/v1/users/me": me(["sangat.read", "todays_count.breakdown"]),
      "/api/v1/todays-count/breakdown": {
        ...COUNTS,
        slot_minutes: 30,
        slots: SLOTS,
      },
    });
    renderView(true);

    expect(
      await screen.findByRole("heading", { level: 2, name: "Breakdown" }),
    ).toBeVisible();
    const table = await screen.findByRole("table");
    const headers = within(table)
      .getAllByRole("columnheader")
      .map((cell) => cell.textContent);
    expect(headers).toEqual([
      "Slot",
      "Check-ins",
      "Check-outs",
      "Currently on site",
      "Checked in so far",
    ]);
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(within(rows[0]).getByText("09:30 am–10:00 am")).toBeVisible();
    expect(within(rows[2]).getByText("so far")).toBeVisible();
    expect(within(rows[2]).getByText("118")).toBeVisible();
    expect(within(rows[0]).queryByText("so far")).toBeNull();
    expect(
      screen.getByRole("img", { name: /check-ins in each slot/i }),
    ).toBeInTheDocument();
    expect(calls("/api/v1/todays-count/breakdown")[0][1]).toEqual({
      params: { slot_minutes: 30 },
    });
  });

  it("makes one request for a breakdown holder and takes the cards from it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    serve({
      "/api/v1/todays-count": OPEN_COUNTS,
      "/api/v1/users/me": me(["sangat.read", "todays_count.breakdown"]),
      "/api/v1/todays-count/breakdown": {
        ...COUNTS,
        slot_minutes: 30,
        slots: SLOTS,
      },
    });
    renderView(true);
    await screen.findByRole("table");
    await expectCards("42", "118");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });

    await expectCards("42", "118");
    expect(calls("/api/v1/todays-count/breakdown").length).toBeGreaterThan(1);
    expect(calls("/api/v1/todays-count")).toHaveLength(0);
  });

  it("shows one trying-again line when a holder's refresh fails", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let fail = false;
    serve({
      "/api/v1/users/me": me(["todays_count.breakdown"]),
      "/api/v1/todays-count/breakdown": () =>
        fail ? httpError(502) : { ...COUNTS, slot_minutes: 30, slots: SLOTS },
    });
    renderView(true);
    await screen.findByRole("table");

    fail = true;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });

    await screen.findByText("Last updated 10:30 am. Trying again.");
    expect(
      screen.getAllByText("Last updated 10:30 am. Trying again."),
    ).toHaveLength(1);
    expect(screen.getByRole("table")).toBeVisible();
    await expectCards("42", "118");
  });

  it("asks for one-hour slots when the switch moves to 1 hour", async () => {
    serve({
      "/api/v1/todays-count": COUNTS,
      "/api/v1/users/me": me(["todays_count.breakdown"]),
      "/api/v1/todays-count/breakdown": (config?: unknown) => {
        const minutes = (config as { params: { slot_minutes: number } }).params
          .slot_minutes;
        return { ...COUNTS, slot_minutes: minutes, slots: SLOTS };
      },
    });
    renderView(true);

    const hour = await screen.findByRole("button", { name: "1 hour" });
    expect(screen.getByRole("button", { name: "30 min" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    fireEvent.click(hour);

    await waitFor(() =>
      expect(
        calls("/api/v1/todays-count/breakdown").some(
          ([, config]) =>
            (config as { params: { slot_minutes: number } }).params
              .slot_minutes === 60,
        ),
      ).toBe(true),
    );
    expect(hour).toHaveAttribute("aria-pressed", "true");
  });

  it("keeps the cards while the other slot size loads and never steps back to an older reply", async () => {
    const NEWER = {
      on_site_now: 50,
      checked_in_today: 120,
      as_of: "2026-12-24T10:35:00+11:00",
    };
    const pending: Record<number, (value: unknown) => void> = {};
    let newer = false;
    vi.mocked(api.get).mockImplementation(async (url: string, config?) => {
      if (url === "/api/v1/users/me") {
        return { data: me(["todays_count.breakdown"]) };
      }
      if (url !== "/api/v1/todays-count/breakdown") {
        throw new Error(`unexpected ${url}`);
      }
      const minutes = (config as { params: { slot_minutes: number } }).params
        .slot_minutes;
      if (!newer) {
        return { data: { ...COUNTS, slot_minutes: minutes, slots: SLOTS } };
      }
      // Later replies wait until the test lets them through.
      const reply = await new Promise((resolve) => {
        pending[minutes] = resolve;
      });
      return { data: reply };
    });
    renderView(true);
    await screen.findByRole("table");
    await expectCards("42", "118");

    newer = true;
    fireEvent.click(screen.getByRole("button", { name: "1 hour" }));
    expect(await screen.findByText("Loading the breakdown…")).toBeVisible();
    await expectCards("42", "118");

    await waitFor(() => expect(pending[60]).toBeDefined());
    await act(async () => {
      pending[60]({ ...NEWER, slot_minutes: 60, slots: SLOTS });
    });
    await expectCards("50", "120");

    fireEvent.click(screen.getByRole("button", { name: "30 min" }));
    await waitFor(() => expect(pending[30]).toBeDefined());
    await expectCards("50", "120");
    expect(screen.getByText("Updated 10:35 am")).toBeVisible();
  });

  it("says when no one has checked in yet", async () => {
    serve({
      "/api/v1/users/me": me(["todays_count.breakdown"]),
      "/api/v1/todays-count/breakdown": {
        ...COUNTS,
        on_site_now: 0,
        checked_in_today: 0,
        slot_minutes: 30,
        slots: [],
      },
    });
    renderView(true);

    expect(await screen.findByText("No check-ins yet today.")).toBeVisible();
    await expectCards("0", "0");
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("keeps the numbers when a refresh fails and says it is trying again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let fail = false;
    serve({
      "/api/v1/todays-count": () => (fail ? httpError(502) : COUNTS),
    });
    renderView(false);
    await expectCards("42", "118");

    fail = true;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });

    await screen.findByText("Last updated 10:30 am. Trying again.");
    await expectCards("42", "118");
    expect(screen.queryByText("Updated 10:30 am")).toBeNull();
  });

  it("shows the set-up message when the database centre is not set", async () => {
    serve({ "/api/v1/todays-count": httpError(409) });
    renderView(false);

    expect(
      await screen.findByText(
        "Today's count is not available: this database's centre is not set. Ask the system administrator to set it.",
      ),
    ).toBeVisible();
    expect(screen.queryByRole("group", { name: "On site now" })).toBeNull();
  });

  it("says it is trying again when the first load fails", async () => {
    serve({ "/api/v1/todays-count": httpError(502) });
    renderView(false);

    expect(
      await screen.findByText("Could not load today's count. Trying again."),
    ).toBeVisible();
  });

  it("keeps the cards when the session has expired", async () => {
    serve({
      "/api/v1/todays-count": COUNTS,
      "/api/v1/users/me": httpError(401),
    });
    renderView(true);

    await waitForUserRetry();
    await expectCards("42", "118");
    expect(screen.queryByRole("link", { name: "Back to SIMS" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Breakdown" })).toBeNull();
  });

  it.each([401, 403])(
    "removes the breakdown, stops asking for it and goes back to the open count when a refresh gets %i",
    async (status) => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      let lost = false;
      serve({
        "/api/v1/todays-count": OPEN_COUNTS,
        "/api/v1/users/me": me(["sangat.read", "todays_count.breakdown"]),
        "/api/v1/todays-count/breakdown": () =>
          lost
            ? httpError(status)
            : { ...COUNTS, slot_minutes: 30, slots: SLOTS },
      });
      renderView(true);
      await screen.findByRole("table");

      lost = true;
      await act(async () => {
        await vi.advanceTimersByTimeAsync(60_000);
      });

      await waitFor(() =>
        expect(screen.queryByRole("heading", { name: "Breakdown" })).toBeNull(),
      );
      expect(screen.queryByRole("table")).toBeNull();
      await expectCards("40", "119");
      const asked = calls("/api/v1/todays-count/breakdown").length;
      await act(async () => {
        await vi.advanceTimersByTimeAsync(120_000);
      });
      expect(calls("/api/v1/todays-count/breakdown")).toHaveLength(asked);
    },
  );

  it("does not ask who is signed in again on each refresh", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    serve({
      "/api/v1/todays-count": COUNTS,
      "/api/v1/users/me": httpError(401),
    });
    renderView(true);
    await waitForUserRetry();
    await expectCards("42", "118");

    for (let minute = 0; minute < 3; minute += 1) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(60_000);
      });
    }

    await expectCards("42", "118");
    // One try and the one retry useCurrentUser sets; none per refresh.
    expect(calls("/api/v1/users/me")).toHaveLength(2);
    expect(calls("/api/v1/todays-count").length).toBeGreaterThanOrEqual(3);
  });
});
