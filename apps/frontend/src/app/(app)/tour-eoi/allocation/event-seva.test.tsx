import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { ComponentProps } from "react";
import type { TourEventSevaPreview } from "@/lib/api-types";
import { EventSeva } from "./event-seva";

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("@/lib/api", () => ({ default: http }));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
const endpoint = "/api/v1/tour-eoi/allocation/melbourne/tour-1/event-seva";
const dates = ["2027-04-24", "2027-04-25"];
const event = {
  id: "tour-1",
  name: "Melbourne Tour 2027",
  archived: false,
  start_date: dates[0],
  end_date: dates[1],
};
const preview: TourEventSevaPreview = {
  dates,
  preview_token: "review-revision",
  ready_count: 1,
  already_assigned_count: 1,
  skipped_count: 2,
  rows: [
    {
      allocation_id: "a",
      display_name: "Guest One",
      area_label: "Parking",
      role: "HEAD_SEVADAR",
      ready_dates: [dates[0]],
      already_assigned_dates: [],
      skipped_dates: [{ date: dates[1], reason: "Unavailable on this day." }],
    },
    {
      allocation_id: "b",
      display_name: "Test Two",
      area_label: "Ushering",
      role: "SECOND_INCHARGE",
      ready_dates: [],
      already_assigned_dates: [dates[1]],
      skipped_dates: [{ date: dates[0], reason: "Unknown availability." }],
    },
  ],
};

function mount(overrides: Partial<ComponentProps<typeof EventSeva>> = {}) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const ui = (
    <QueryClientProvider client={client}>
      <EventSeva
        host="melbourne"
        event={event}
        canPublish
        draftCount={2}
        accessKey="host-grant"
        {...overrides}
      />
    </QueryClientProvider>
  );
  render(ui);
  return userEvent.setup();
}

it("previews the selected event days before saving and shows the guest's event-only assignment", async () => {
  http.post.mockResolvedValueOnce({ data: preview }).mockResolvedValueOnce({
    data: { created_count: 1, already_assigned_count: 1, skipped_count: 2 },
  });
  http.get.mockResolvedValue({
    data: {
      total: 2,
      items: [
        {
          id: "record-1",
          display_name: "Guest One",
          source_location_slug: "tasmania",
          seva_area_label: "Parking",
          service_date: dates[0],
          assignment_kind: "event_only",
          role: "HEAD_SEVADAR",
        },
        {
          id: "record-2",
          display_name: "Test Two",
          source_location_slug: "melbourne",
          seva_area_label: "Ushering",
          service_date: dates[1],
          assignment_kind: "profile",
          needs_review: true,
          role: "RELIEF_SEVADAR",
        },
      ],
    },
  });
  const user = mount();
  expect(http.get).not.toHaveBeenCalled();
  await user.click(
    screen.getByRole("button", { name: "Allocate seva to event" }),
  );
  const modal = within(await screen.findByRole("dialog"));
  expect(
    modal.getByRole("button", { name: "Preview assignments" }),
  ).toBeDisabled();
  await user.click(modal.getByRole("button", { name: "Select all dates" }));
  expect(http.post).not.toHaveBeenCalled();
  await user.click(modal.getByRole("button", { name: "Preview assignments" }));
  const table = within(
    await modal.findByRole("table", { name: "Event seva preview" }),
  );
  expect(http.post).toHaveBeenCalledExactlyOnceWith(endpoint + "/preview", {
    dates,
  });
  expect(
    table.getByRole("row", {
      name: /Guest One Parking Role: Head Incharge Ready: 24 Apr 2027 Skipped: 25 Apr 2027/,
    }),
  ).toBeVisible();
  expect(
    table.getByRole("row", {
      name: /Test Two Ushering Role: Second Incharge Already assigned:/,
    }),
  ).toBeVisible();
  await user.selectOptions(modal.getByRole("combobox"), "ready");
  expect(table.queryByText("Test Two")).toBeNull();
  await user.click(modal.getByRole("button", { name: "Save 1 roster day" }));
  expect(
    await modal.findByRole("heading", { name: "Event seva saved" }),
  ).toBeVisible();
  expect(http.post).toHaveBeenNthCalledWith(2, endpoint + "/confirm", {
    dates,
    preview_token: preview.preview_token,
  });
  await user.click(modal.getByRole("button", { name: "View event seva" }));
  const saved = within(
    await screen.findByRole("table", { name: "Assigned event seva" }),
  );
  const guestRow = within(saved.getByRole("row", { name: /Guest One/ }));
  expect(guestRow.getByText("Event only · no linked profile")).toBeVisible();
  expect(
    within(saved.getByRole("row", { name: /Test Two/ })).getByText(
      "Needs review – linked seva changed",
    ),
  ).toBeVisible();
  expect(guestRow.getByRole("cell", { name: "Tasmania" })).toBeVisible();
  expect(
    guestRow.getByRole("cell", { name: "Parking Role: Head Incharge" }),
  ).toBeVisible();
  expect(
    within(saved.getByRole("row", { name: /Test Two/ })).getByText(
      "Role: Relief Sevadar",
    ),
  ).toBeVisible();
  expect(guestRow.getByRole("cell", { name: "24 Apr 2027" })).toBeVisible();
  expect(http.get).toHaveBeenCalledExactlyOnceWith(endpoint, {
    params: { offset: 0, limit: 25 },
    signal: expect.anything(),
  });
});

it("shows the previous team and explicitly confirms replacement", async () => {
  http.post
    .mockResolvedValueOnce({
      data: {
        ...preview,
        rows: [
          {
            ...preview.rows[0],
            replacements: [
              { date: dates[0], previous_area_label: "Welcome desk" },
            ],
          },
        ],
      },
    })
    .mockResolvedValueOnce({
      data: {
        created_count: 1,
        already_assigned_count: 0,
        skipped_count: 0,
        replaced_count: 1,
      },
    });
  const user = mount();
  await user.click(
    screen.getByRole("button", { name: "Allocate seva to event" }),
  );
  const modal = within(await screen.findByRole("dialog"));
  await user.click(modal.getByRole("button", { name: "Select all dates" }));
  await user.click(modal.getByRole("button", { name: "Preview assignments" }));
  expect(await modal.findByText("Replace Welcome desk:")).toBeVisible();
  expect(modal.getByText(/Manually added Seva stays in SIMS/)).toBeVisible();
  await user.click(
    modal.getByRole("button", { name: "Save and replace previous team" }),
  );
  expect(http.post).toHaveBeenNthCalledWith(2, endpoint + "/confirm", {
    dates,
    preview_token: preview.preview_token,
    confirm_replacements: true,
  });
  expect(await modal.findByText(/1 previous team day replaced/)).toBeVisible();
});

it("requires a new preview after a concurrent edit; an already-assigned day cannot be saved again", async () => {
  http.post
    .mockResolvedValueOnce({ data: preview })
    .mockRejectedValueOnce({ response: { status: 409 } })
    .mockResolvedValueOnce({
      data: {
        ...preview,
        dates: [dates[1]],
        ready_count: 0,
        already_assigned_count: 1,
        rows: [preview.rows[1]],
      },
    });
  const user = mount();
  await user.click(
    screen.getByRole("button", { name: "Allocate seva to event" }),
  );
  const modal = within(await screen.findByRole("dialog"));
  await user.click(modal.getByRole("button", { name: "Select all dates" }));
  await user.click(modal.getByRole("button", { name: "Preview assignments" }));
  await user.click(
    await modal.findByRole("button", { name: "Save 1 roster day" }),
  );
  expect(await modal.findByRole("alert")).toHaveTextContent(
    "Review them again",
  );
  expect(modal.queryByRole("button", { name: "Save 1 roster day" })).toBeNull();
  await user.click(modal.getByRole("checkbox", { name: "24 Apr 2027" }));
  await user.click(modal.getByRole("button", { name: "Preview assignments" }));
  expect(
    await modal.findByText("No new assignments to save for these days."),
  ).toBeVisible();
  expect(
    modal.getByRole("button", { name: "Save 0 roster days" }),
  ).toBeDisabled();
  expect(http.post).toHaveBeenNthCalledWith(3, endpoint + "/preview", {
    dates: [dates[1]],
  });
});

it.each([
  { event: { ...event, archived: true } },
  { canPublish: false },
  { draftCount: 0 },
  { event: { ...event, start_date: null } },
  { event: { ...event, end_date: null } },
])(
  "keeps the published roster readable without offering an invalid publish action (%j)",
  async (props) => {
    http.get.mockResolvedValue({ data: { total: 0, items: [] } });
    const user = mount(props);
    expect(
      screen.queryByRole("button", { name: "Allocate seva to event" }),
    ).toBeNull();
    await user.click(screen.getByRole("button", { name: "View event seva" }));
    expect(
      await screen.findByText("No event assignments have been saved yet."),
    ).toBeVisible();
    expect(http.post).not.toHaveBeenCalled();
  },
);

it("lets a planner choose specific in-range days even for a long event", async () => {
  const user = mount({ event: { ...event, end_date: "2027-07-01" } });
  await user.click(
    screen.getByRole("button", { name: "Allocate seva to event" }),
  );
  const modal = within(await screen.findByRole("dialog"));
  const input = modal.getByLabelText("Event day");
  const add = modal.getByRole("button", { name: "Add date" });
  fireEvent.change(input, { target: { value: "2027-08-01" } });
  expect(add).toBeDisabled();
  fireEvent.change(input, { target: { value: "2027-06-14" } });
  await user.click(add);
  expect(
    modal.getByRole("button", { name: "Preview assignments" }),
  ).toBeEnabled();
  await user.click(modal.getByRole("button", { name: "Remove 14 Jun 2027" }));
  expect(
    modal.getByRole("button", { name: "Preview assignments" }),
  ).toBeDisabled();
  expect(http.post).not.toHaveBeenCalled();
});
