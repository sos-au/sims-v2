import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  RosterPageCheckbox,
  RosterSelectMatching,
  RosterSelection,
  SELECTION_LIMIT,
} from "./roster-selection";

afterEach(cleanup);
const ids = (count: number) =>
  Array.from({ length: count }, (_, i) => String(i));

it("keeps the unselected header useful without rendering an empty actions bar", async () => {
  const onSelect = vi.fn();
  const onAssign = vi.fn();
  function Harness() {
    const [selected, setSelected] = useState<Set<string>>(new Set());
    const pick = (ids: string[], checked: boolean) => {
      onSelect(ids, checked);
      setSelected(new Set(checked ? ids : []));
    };
    const props = { selected, disabled: false, onSelect: pick };
    return (
      <section aria-label="Allocation workspace">
        <RosterPageCheckbox pageIds={["1", "2"]} {...props} />
        <RosterSelectMatching matchingIds={["1", "2", "3"]} {...props} />
        <RosterSelection
          selected={selected}
          hiddenCount={0}
          disabled={false}
          pending={false}
          open={false}
          onClear={() => setSelected(new Set())}
          onAssign={onAssign}
        />
      </section>
    );
  }
  render(<Harness />);
  const user = userEvent.setup();
  expect(screen.queryByRole("group", { name: "Roster selection" })).toBeNull();
  await user.click(
    screen.getByRole("button", { name: "Select all 3 matching" }),
  );
  expect(onSelect).toHaveBeenCalledWith(["1", "2", "3"], true);
  expect(
    screen.getByRole("checkbox", { name: "Select this page" }),
  ).toBeChecked();
  const bar = within(screen.getByRole("group", { name: "Roster selection" }));
  expect(bar.getByRole("status")).toHaveTextContent("3 selected");
  const assign = bar.getByRole("button", { name: "Assign selected" });
  await waitFor(() => expect(assign).toHaveFocus());
  await user.click(assign);
  expect(onAssign).toHaveBeenCalledWith(assign);
  await user.click(bar.getByRole("button", { name: "Clear selection" }));
  expect(screen.queryByRole("group", { name: "Roster selection" })).toBeNull();
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Select all 3 matching" }),
    ).toHaveFocus(),
  );
});

it("preserves native indeterminate state and deselects a full page at the 100-person cap", async () => {
  const user = userEvent.setup();
  const onSelect = vi.fn();
  const { rerender } = render(
    <RosterPageCheckbox
      pageIds={["1", "2"]}
      selected={new Set(["1"])}
      disabled={false}
      onSelect={onSelect}
    />,
  );
  const header = screen.getByRole("checkbox", { name: "Select this page" });
  expect(header).toBePartiallyChecked();
  await user.click(header);
  expect(onSelect).toHaveBeenLastCalledWith(["1", "2"], true);
  rerender(
    <RosterPageCheckbox
      pageIds={["1", "2"]}
      selected={new Set(ids(SELECTION_LIMIT))}
      disabled={false}
      onSelect={onSelect}
    />,
  );
  expect(header).toBeChecked();
  expect(header).toBeEnabled();
  await user.click(header);
  expect(onSelect).toHaveBeenLastCalledWith(["1", "2"], false);
  rerender(
    <RosterPageCheckbox
      pageIds={["99", "100"]}
      selected={new Set(ids(SELECTION_LIMIT))}
      disabled={false}
      onSelect={onSelect}
    />,
  );
  expect(header).toBePartiallyChecked();
  expect(header).toBeDisabled();
});

it("adds only as many unselected matches as fit, excluding people selected on other pages", async () => {
  const onSelect = vi.fn();
  const user = userEvent.setup();
  const { rerender } = render(
    <RosterSelectMatching
      matchingIds={["96", "97", "98", "99", "100", "101"]}
      selected={new Set(ids(98))}
      disabled={false}
      onSelect={onSelect}
    />,
  );
  await user.click(screen.getByRole("button", { name: "Add next 2 matching" }));
  expect(onSelect).toHaveBeenCalledWith(["98", "99"], true);
  rerender(
    <RosterSelectMatching
      matchingIds={["100"]}
      selected={new Set(ids(SELECTION_LIMIT))}
      disabled={false}
      onSelect={onSelect}
    />,
  );
  expect(screen.queryByRole("button")).toBeNull();
});

it("announces hidden applicants and limits once and keeps in-flight actions disabled", () => {
  render(
    <RosterSelection
      selected={new Set(ids(SELECTION_LIMIT))}
      hiddenCount={4}
      disabled
      pending
      open
      onAssign={vi.fn()}
      onClear={vi.fn()}
      deallocate={
        <button type="button" disabled>
          Deallocate selected
        </button>
      }
    />,
  );
  expect(screen.getByRole("status")).toHaveTextContent(
    "100 selected · 4 hidden by current filters · 100-person limit reached",
  );
  expect(
    screen.getByRole("button", { name: "Assign selected" }),
  ).toHaveAttribute("aria-expanded", "true");
  for (const button of screen.getAllByRole("button"))
    expect(button).toBeDisabled();
});
