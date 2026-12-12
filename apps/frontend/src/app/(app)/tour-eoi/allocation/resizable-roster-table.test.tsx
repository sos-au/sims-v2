import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { useState, type ComponentProps } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { ResizableRosterTable } from "./resizable-roster-table";

const key = "sims.eoi.roster-column-widths.v1";
const hiddenKey = "sims.eoi.roster-hidden-columns.v1";
function setup(
  props: Partial<ComponentProps<typeof ResizableRosterTable>> = {},
) {
  return render(
    <ResizableRosterTable
      attendanceLabel="Attendance (last 12 months)"
      {...props}
    >
      <tbody>
        <tr>
          <td colSpan={7}>Applicant editor</td>
        </tr>
      </tbody>
    </ResizableRosterTable>,
  );
}
const openColumns = () =>
  fireEvent.click(screen.getByRole("button", { name: "Columns" }));
const closeColumns = () =>
  fireEvent.keyDown(screen.getByRole("menu", { name: "Roster columns" }), {
    key: "Escape",
  });
const toggleColumn = (name: string) =>
  fireEvent.click(screen.getByRole("menuitemcheckbox", { name }));
const handle = (name: string) =>
  screen.getByRole("separator", { name: `Resize ${name} column` });
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.localStorage.removeItem(key);
  window.localStorage.removeItem(hiddenKey);
});

it("keeps selection fixed and gives each data column a labelled resize handle", () => {
  setup();
  expect(screen.getAllByRole("separator")).toHaveLength(7);
  expect(screen.queryByRole("separator", { name: /selection/i })).toBeNull();
  expect(handle("Applicant")).toHaveAttribute(
    "aria-controls",
    screen.getByRole("table").id,
  );
  expect(
    screen.getByRole("columnheader", { name: "Attendance (last 12 months)" }),
  ).toBeInTheDocument();
  expect(screen.getByText("Applicant editor")).toHaveAttribute("colspan", "7");
  openColumns();
  expect(
    screen.getByRole("menuitem", { name: "Reset column widths" }),
  ).toHaveAttribute("aria-disabled", "true");
});

it("resizes by keyboard, clamps both ends, remembers widths only and can reset", () => {
  window.localStorage.setItem(
    key,
    JSON.stringify([220, 160, 160, 136, 144, 260]),
  );
  const view = setup();
  fireEvent.keyDown(handle("Applicant"), { key: "ArrowRight", shiftKey: true });
  // Widths saved before the Age column keep their values; Age gets its minimum.
  expect(JSON.parse(window.localStorage.getItem(key)!)).toEqual([
    260, 120, 80, 160, 136, 144, 260,
  ]);
  fireEvent.keyDown(handle("Applicant"), { key: "ArrowLeft" });
  expect(handle("Applicant")).toHaveAttribute("aria-valuenow", "252");
  fireEvent.keyDown(handle("Applicant"), { key: "End" });
  expect(handle("Applicant")).toHaveAttribute("aria-valuenow", "800");
  expect(handle("Attendance")).toHaveAttribute("aria-valuenow", "112");
  fireEvent.keyDown(handle("Applicant"), { key: "Home" });
  view.unmount();
  setup();
  expect(handle("Applicant")).toHaveAttribute("aria-valuenow", "168");
  openColumns();
  fireEvent.click(
    screen.getByRole("menuitem", { name: "Reset column widths" }),
  );
  expect(window.localStorage.getItem(key)).toBeNull();
  expect(screen.getByRole("table")).not.toHaveAttribute("data-sized");
});

it("saves only optional columns; keyboard sizing still targets the next visible neighbour", () => {
  window.localStorage.setItem(
    key,
    JSON.stringify([220, 160, 160, 136, 144, 260]),
  );
  const view = setup();
  openColumns();
  expect(screen.getAllByRole("menuitemcheckbox")).toHaveLength(5);
  expect(
    screen.queryByRole("menuitemcheckbox", {
      name: /Applicant|Tour allocation/,
    }),
  ).toBeNull();
  toggleColumn("Attendance");
  expect(
    screen.getByRole("menuitemcheckbox", {
      name: "Attendance",
      checked: false,
    }),
  ).toBeInTheDocument();
  toggleColumn("Age");
  closeColumns();
  const table = screen.getByRole("table");
  expect(table).toHaveAttribute("data-hidden-columns", "attendance age");
  expect(
    table.querySelector('col[data-roster-column="attendance"]'),
  ).toBeNull();
  expect(
    within(table).queryByRole("columnheader", { name: /Attendance/ }),
  ).toBeNull();
  fireEvent.keyDown(handle("Applicant"), { key: "ArrowRight", shiftKey: true });
  expect(JSON.parse(window.localStorage.getItem(key)!)).toEqual([
    260, 160, 80, 120, 136, 144, 260,
  ]);
  view.unmount();
  setup();
  expect(
    screen.queryByRole("separator", { name: "Resize Attendance column" }),
  ).toBeNull();
  openColumns();
  toggleColumn("Attendance");
  closeColumns();
  expect(handle("Attendance")).toHaveAttribute("aria-valuenow", "160");
  openColumns();
  toggleColumn("Availability");
  fireEvent.click(screen.getByRole("menuitem", { name: "Restore defaults" }));
  expect(window.localStorage.getItem(key)).toBeNull();
  expect(window.localStorage.getItem(hiddenKey)).toBeNull();
  expect(screen.getAllByRole("separator")).toHaveLength(7);
});

it("measures each visible header by identifier rather than its DOM index", () => {
  window.localStorage.setItem(
    hiddenKey,
    JSON.stringify(["attendance", "applicant", "selection", "unknown"]),
  );
  setup();
  const target = screen.getByRole("columnheader", { name: "Availability" });
  vi.spyOn(target, "getBoundingClientRect").mockReturnValue({
    width: 190,
  } as DOMRect);
  fireEvent.keyDown(handle("Availability"), { key: "ArrowLeft" });
  expect(handle("Applicant")).toBeInTheDocument();
  expect(handle("Availability")).toHaveAttribute("aria-valuenow", "182");
});

it("mounts tools in the heading once and includes an operable select-page header", () => {
  function Integrated() {
    const [host, setHost] = useState<HTMLElement | null>(null);
    return (
      <>
        <header ref={setHost} />
        <ResizableRosterTable
          attendanceLabel="Attendance"
          toolsContainer={host}
          selectionControl={
            <input type="checkbox" aria-label="Select this page" />
          }
        >
          <tbody>
            <tr>
              <td>Test row</td>
            </tr>
          </tbody>
        </ResizableRosterTable>
      </>
    );
  }
  render(<Integrated />);
  expect(screen.getAllByRole("button", { name: "Columns" })).toHaveLength(1);
  expect(
    within(screen.getByRole("banner")).getByRole("button", { name: "Columns" }),
  ).toBeInTheDocument();
  const box = within(
    screen.getByRole("columnheader", { name: "Select this page" }),
  ).getByRole("checkbox", { name: "Select this page" });
  fireEvent.click(box);
  expect(box).toBeChecked();
});

it("does not create a fallback toolbar while waiting for the page heading", () => {
  setup({ toolsContainer: null });
  expect(screen.queryByRole("button", { name: "Columns" })).toBeNull();
});

it("previews a drag without writing, cancels on loss of capture, and saves on pointer up", () => {
  setup();
  const edge = handle("Availability");
  Object.defineProperty(edge, "setPointerCapture", { value: vi.fn() });
  const move = (type: string, x: number) =>
    fireEvent(
      edge,
      new PointerEvent(type, {
        bubbles: true,
        button: 0,
        pointerId: 1,
        clientX: x,
      }),
    );
  move("pointerdown", 200);
  move("pointermove", 230);
  expect(edge).toHaveAttribute("aria-valuenow", "142");
  expect(window.localStorage.getItem(key)).toBeNull();
  move("lostpointercapture", 230);
  expect(screen.getByRole("table")).not.toHaveAttribute("data-sized");
  move("pointerdown", 200);
  move("pointerup", 225);
  expect(JSON.parse(window.localStorage.getItem(key)!)[3]).toBe(137);
});

it("falls back to automatic layout with invalid preferences and works when storage is blocked", () => {
  window.localStorage.setItem(key, '["bad"]');
  setup();
  expect(screen.getByRole("table")).not.toHaveAttribute("data-sized");
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("Blocked");
  });
  fireEvent.keyDown(handle("Availability"), { key: "ArrowRight" });
  expect(handle("Availability")).toHaveAttribute("aria-valuenow", "120");
});
