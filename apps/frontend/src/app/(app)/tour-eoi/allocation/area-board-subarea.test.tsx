import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { AreaBoard } from "./area-board";

type Props = ComponentProps<typeof AreaBoard>;
const targets: Props["targets"] = [
  {
    id: "hall-desk",
    label: "Tour / Hall / Desk",
    required_count: 3,
    assigned_count: 1,
    notes: "Bring a lanyard",
  },
  {
    id: "bus",
    label: "Tour / Parking / Bus",
    required_count: 5,
    assigned_count: 0,
  },
  {
    id: "kitchen-desk",
    label: "Tour / Kitchen / Desk",
    required_count: 1,
    assigned_count: 1,
  },
  {
    id: "gate",
    label: "Tour / Parking / Gate",
    required_count: 1,
    assigned_count: 2,
  },
];
function setup() {
  const props: Props = {
    host: "melbourne",
    targets,
    candidates: [],
    bySubmission: new Map(),
    pending: false,
    onAssignPeople: vi.fn<Props["onAssignPeople"]>(),
    onFindPeople: vi.fn(),
    onViewTeam: vi.fn(),
  };
  const { rerender } = render(<AreaBoard {...props} />);
  return {
    props,
    refresh: (next: Props["targets"]) =>
      rerender(<AreaBoard {...props} targets={next} />),
  };
}
const subArea = () => screen.getByRole("combobox", { name: "Sub-area" });
const select = (value: string) =>
  fireEvent.change(subArea(), { target: { value } });
function expectCounts(short: number, full: number, over: number, open: number) {
  for (const [lane, count] of [
    ["Needs people", short],
    ["Demand met", full],
    ["Over demand", over],
  ] as const) {
    const section = within(screen.getByRole("region", { name: lane }));
    expect(section.getByRole("heading", { level: 3 })).toHaveTextContent(
      lane + count,
    );
    expect(section.queryAllByRole("listitem")).toHaveLength(count);
  }
  expect(screen.getByRole("definition")).toHaveTextContent(
    new RegExp("^" + open + "$"),
  );
}
afterEach(cleanup);

it("shows only the chosen target across lanes, even when other targets share its sub-area name", () => {
  const { props } = setup();
  expectCounts(2, 1, 1, 7);
  expect(
    within(subArea()).getByRole("option", { name: "All sub-areas" }),
  ).toHaveValue("");
  select("hall-desk");
  expectCounts(1, 0, 0, 2);
  expect(
    screen.getByRole("button", { name: "Assign people to Tour / Hall / Desk" }),
  ).toBeEnabled();
  expect(screen.getAllByText("No matching sub-areas")).toHaveLength(2);

  select("kitchen-desk");
  expectCounts(0, 1, 0, 0);
  expect(screen.getByRole("button", { name: /Assign people/ })).toBeEnabled();
  fireEvent.click(
    screen.getByRole("button", { name: "View team for Tour / Kitchen / Desk" }),
  );
  expect(props.onViewTeam).toHaveBeenCalledExactlyOnceWith("kitchen-desk");
  select("gate");
  expectCounts(0, 0, 1, 0);
  select("");
  expectCounts(2, 1, 1, 7);
  expect(props.onAssignPeople).not.toHaveBeenCalled();
});

it("follows a selected sub-area when its lane changes and clears a removed target on refresh", () => {
  const { refresh } = setup();
  select("hall-desk");
  refresh(
    targets.map((t) =>
      t.id === "hall-desk" ? { ...t, assigned_count: 3 } : t,
    ),
  );
  expect(subArea()).toHaveValue("hall-desk");
  expectCounts(0, 1, 0, 0);
  refresh(targets.filter((t) => t.id !== "hall-desk"));
  expect(subArea()).toHaveValue("");
  expectCounts(1, 1, 1, 5);
  refresh([]);
  expect(
    screen.getByText("No planned areas for this event yet."),
  ).toBeVisible();
  expect(screen.queryByRole("combobox", { name: "Sub-area" })).toBeNull();
});

it("shows the planned-places note on its area card only when there is one", () => {
  setup();
  const card = (id: string) =>
    document.querySelector<HTMLElement>(`[data-coverage-target="${id}"]`)!;
  const note = within(card("hall-desk")).getByText(/Bring a lanyard/);
  expect(note).toHaveTextContent("Note: Bring a lanyard");
  expect(within(note).getByText("Note:").tagName).toBe("STRONG");
  expect(screen.getAllByText(/Bring a lanyard/)).toHaveLength(1);
  expect(card("bus")).not.toHaveTextContent("lanyard");
  expect(card("kitchen-desk")).not.toHaveTextContent("lanyard");
});
