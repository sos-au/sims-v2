import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import api from "@/lib/api";
import { Roster } from "./roster";

vi.mock("@/lib/api", () => ({ default: { get: vi.fn(), post: vi.fn() } }));
const child = {
  key: "s:child",
  name: "Junior Test",
  age: 14,
  gender: "F",
  source_centre: "Melbourne",
  areas: ["Parking", "Kitchen"],
};
function show(family = false, registered = false, relatives = false) {
  const session = {
    id: "lunch",
    day: "2027-04-16",
    mode: family ? "sevadars_and_family" : "sevadars_only",
  };
  const people = registered
    ? [
        {
          ...child,
          registration_id: "r1",
          version: 1,
          checked_in_at: "2027-04-01T00:00:00Z",
        },
      ]
    : [child];
  const roster = relatives
    ? [
        {
          key: "p:guest",
          name: "Alex Test",
          sponsor: child.key,
          relationship: "Sibling",
          registration_id: "r2",
          areas: [],
        },
        { key: "s:other", name: "Ben Test", areas: ["Transport"] },
        ...people,
      ]
    : people;
  vi.mocked(api.get).mockResolvedValue({ data: { session, people: roster } });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <Roster url="/event" tour="Tour" scope="test" archived={false} />
    </QueryClientProvider>,
  );
}
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

it("registers a child as a sevadar without fetching family in sevadars-only mode", async () => {
  show();
  fireEvent.click(await screen.findByText("Register"));
  expect(screen.queryByText("Who else is attending?")).toBeNull();
  expect(screen.queryByLabelText("Full name")).toBeNull();
  expect(screen.queryByLabelText(/Find a sevadar/)).toBeNull();
  expect(api.get).toHaveBeenCalledTimes(1);
  fireEvent.click(await screen.findByText(/Confirm registration \(1\)/));
  await waitFor(() =>
    expect(api.post).toHaveBeenCalledWith("/event/register", {
      sponsor: child.key,
      guests: [],
    }),
  );
});

it("opens on manual entry and only counts complete non-sevadars", async () => {
  show(true, true);
  fireEvent.click(await screen.findByText("Add family"));
  const name = await screen.findByLabelText("Full name");
  expect(screen.queryByLabelText(/Find a sevadar/)).toBeNull();
  const confirm = screen.getByRole("button", { name: "Confirm registration" });
  expect(confirm.hasAttribute("disabled")).toBe(true);
  fireEvent.change(name, { target: { value: "  Ava Test " } });
  expect(confirm.hasAttribute("disabled")).toBe(true);
  fireEvent.change(screen.getByLabelText("Relationship"), {
    target: { value: "Child" },
  });
  fireEvent.click(screen.getByText("+ Add another non-sevadar"));
  expect(screen.getAllByLabelText("Full name")).toHaveLength(2);
  fireEvent.click(screen.getByText("Existing sevadar"));
  expect(screen.getByDisplayValue("Ava Test")).toBeTruthy();
  fireEvent.click(screen.getByText("Non-sevadar"));
  fireEvent.click(screen.getByText("Confirm registration (1)"));
  await waitFor(() =>
    expect(api.post).toHaveBeenCalledWith("/event/register", {
      sponsor: child.key,
      guests: [{ name: "Ava Test", relationship: "Child" }],
    }),
  );
});

it("links a registered sevadar by ID without counting a new registration", async () => {
  show(true, true);
  fireEvent.click(await screen.findByText("Add family"));
  vi.mocked(api.get).mockResolvedValueOnce({
    data: [
      {
        sevadar_id: "other",
        name: "Sam Test",
        number: 120,
        centre: "Melbourne",
        registered: true,
        blocked_reason: null,
      },
    ],
  });
  fireEvent.click(screen.getByText("Existing sevadar"));
  const search = screen.getByLabelText(/Find a sevadar/);
  fireEvent.change(search, { target: { value: "120" } });
  fireEvent.keyDown(search, { key: "Enter" });
  fireEvent.click(
    await screen.findByRole("button", { name: "Select Sam Test" }),
  );
  expect(api.get).toHaveBeenCalledWith(
    "/event/sevadars",
    expect.objectContaining({ params: { q: "120" } }),
  );
  expect(screen.getByText(/keeps existing pass/)).toBeTruthy();
  expect(api.post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("Relationship"), {
    target: { value: "Spouse" },
  });
  fireEvent.click(screen.getByText("Confirm family link"));
  await waitFor(() =>
    expect(api.post).toHaveBeenCalledWith("/event/register", {
      sponsor: child.key,
      guests: [],
      sevadars: [{ sevadar_id: "other", relationship: "Spouse" }],
    }),
  );
});

it("opens family registration without requesting or suggesting household members", async () => {
  show(true);
  fireEvent.click(await screen.findByText("Register"));
  await screen.findByText("Who else is attending?");
  expect(screen.queryByText("Household members")).toBeNull();
  expect(api.get).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByText("Confirm registration (1)"));
  await waitFor(() =>
    expect(api.post).toHaveBeenCalledWith("/event/register", {
      sponsor: child.key,
      guests: [],
    }),
  );
});

it("keeps relatives below their sevadar and retains their relationship when filtered alone", async () => {
  show(true, true, true);
  await screen.findByText("Alex Test");
  const names = () =>
    screen
      .getAllByRole("group")
      .map((group) => group.getAttribute("aria-label"));
  expect(names()).toEqual(["Ben Test", "Junior Test", "Alex Test"]);
  fireEvent.change(screen.getByRole("searchbox"), {
    target: { value: "Alex" },
  });
  expect(names()).toEqual(["Alex Test"]);
  expect(screen.getByText("Sibling · Junior Test")).toBeTruthy();
  fireEvent.change(screen.getByRole("searchbox"), {
    target: { value: "Junior" },
  });
  expect(names()).toEqual(["Junior Test", "Alex Test"]);
});

it("groups registered people by age and area without duplicating totals", async () => {
  show(true, true, true);
  fireEvent.click(await screen.findByText("Reports"));
  const table = within(screen.getByRole("table"));
  expect(table.getByRole("rowheader", { name: "Under 18" })).toBeTruthy();
  expect(table.getByRole("rowheader", { name: "Unknown" })).toBeTruthy();
  expect(screen.queryByText("Ben Test")).toBeNull();
  fireEvent.change(screen.getByLabelText("Group by"), {
    target: { value: "area" },
  });
  expect(table.getByRole("row", { name: "Parking 2 2 1 1 0" })).toBeTruthy();
  expect(table.getByRole("row", { name: "Kitchen 2 2 1 1 0" })).toBeTruthy();
  expect(
    table.getByRole("row", { name: "Unique people 2 2 1 1 0" }),
  ).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Then by"), {
    target: { value: "age" },
  });
  fireEvent.change(screen.getByLabelText("Seva area"), {
    target: { value: "Kitchen" },
  });
  fireEvent.change(screen.getByLabelText("Gender"), {
    target: { value: "Female" },
  });
  expect(
    table.getByRole("row", { name: "Kitchen Under 18 1 1 1 1 0" }),
  ).toBeTruthy();
  expect(table.queryByText("Parking")).toBeNull();
  expect(screen.queryByText("Alex Test")).toBeNull();
  fireEvent.click(screen.getByText("Clear filters"));
  fireEvent.change(screen.getByLabelText("Include"), {
    target: { value: "Full roster" },
  });
  expect(
    table.getByRole("row", { name: "Unique people 3 2 1 1 0" }),
  ).toBeTruthy();
  expect(screen.getByText("Ben Test")).toBeTruthy();
});

it("saves only the report definition and reopens it from the shared list", async () => {
  show(true, true);
  fireEvent.click(await screen.findByText("Reports"));
  fireEvent.change(screen.getByLabelText("Group by"), {
    target: { value: "area" },
  });
  fireEvent.change(screen.getByLabelText("Then by"), {
    target: { value: "age" },
  });
  fireEvent.change(screen.getByRole("searchbox"), {
    target: { value: "Junior" },
  });
  const definition = {
    name: "Lunch by area",
    settings: {
      group: "area",
      split: "age",
      population: "Registered",
      age: "",
      area: "",
      gender: "",
      kind: "",
      centre: "",
    },
  };
  const saved = { ...definition, version: 1, id: "test-id" };
  vi.mocked(api.post).mockResolvedValueOnce({ data: saved });
  vi.mocked(api.get).mockResolvedValueOnce({
    data: {
      session: { id: "lunch", day: "2027-04-16", mode: "sevadars_and_family" },
      people: [{ ...child, registration_id: "r1" }],
      reports: [saved],
    },
  });
  fireEvent.click(screen.getByText("Save report"));
  fireEvent.change(await screen.findByLabelText("Report name"), {
    target: { value: definition.name },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save new report" }));
  await waitFor(() =>
    expect(api.post).toHaveBeenCalledWith("/event/reports", definition),
  );
  await screen.findByText("Report saved for event planners.");
  fireEvent.click(screen.getByText("New report"));
  expect((screen.getByLabelText("Group by") as HTMLSelectElement).value).toBe(
    "age",
  );
  fireEvent.click(screen.getByText(definition.name));
  expect((screen.getByLabelText("Group by") as HTMLSelectElement).value).toBe(
    "area",
  );
  expect((screen.getByLabelText("Then by") as HTMLSelectElement).value).toBe(
    "age",
  );
});

it("requires confirmation after scanning and hides the prior match on a failed scan", async () => {
  show(false, true);
  fireEvent.click(await screen.findByText("Distribution"));
  vi.mocked(api.post)
    .mockResolvedValueOnce({ data: "r1" })
    .mockRejectedValueOnce(new Error("Invalid pass"));
  const scan = (code: string) => {
    fireEvent.change(screen.getByLabelText("Scan pass"), {
      target: { value: code },
    });
    fireEvent.click(screen.getByText("Find pass"));
  };
  scan("first");
  await screen.findByText("Pass found");
  expect(screen.getByText("Mark received")).toBeTruthy();
  scan("bad");
  await screen.findByRole("alert");
  expect(screen.queryByText("Mark received")).toBeNull();
  expect(api.post).toHaveBeenCalledTimes(2);
});
