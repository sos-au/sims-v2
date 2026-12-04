import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { PlacementForm } from "./placement-form";

afterEach(cleanup);

const targets = [
  { id: "bus", label: "Transport", required_count: 40, assigned_count: 8 },
  { id: "hall", label: "Hall", required_count: 10, assigned_count: 3 },
  { id: "store", label: "Store", required_count: 8, assigned_count: 4 },
];

it("previews the whole group in the picker and keeps the selected area's forecast current", async () => {
  const user = userEvent.setup();
  const props = {
    host: "melbourne" as const,
    targets,
    count: 7,
    placements: [],
    pending: false,
    onSave: vi.fn(),
    onCancel: vi.fn(),
  };
  const { rerender } = render(<PlacementForm {...props} />);
  const input = screen.getByRole("combobox", { name: "Seva area" });
  await user.click(input);
  const available = await screen.findByRole("option", {
    name: /Transport.*32 places left.*25 places left after allocation/i,
  });
  expect(
    screen.getByRole("option", {
      name: /Hall.*7 places left.*0 places left after allocation/i,
    }),
  ).not.toHaveAttribute("aria-disabled", "true");
  expect(
    screen.getByRole("option", { name: /Store.*4 places left.*over by 3/i }),
  ).toHaveAttribute("aria-disabled", "true");
  await user.click(available);
  expect(input).toHaveAccessibleDescription(
    "32 places left · 25 places left after allocation",
  );
  expect(screen.getByRole("button", { name: "Assign seva" })).toBeEnabled();
  rerender(<PlacementForm {...props} count={33} />);
  expect(input).toHaveAccessibleDescription(/32 places left.*over by 1/i);
  expect(screen.getByRole("button", { name: "Assign seva" })).toBeDisabled();
  expect(props.onSave).not.toHaveBeenCalled();
});

it("doesn't count the same person's place twice when editing a full area", async () => {
  const user = userEvent.setup();
  const current = {
    id: "p",
    submission_id: "e",
    sevadar_id: "s",
    display_name: "Test Person",
    source_centre_name: "Melbourne",
    target_id: "store",
    target_label: "Store",
    notes: "",
    version: 1,
    eligible: true,
    role: "SEVADAR" as const,
  };
  render(
    <PlacementForm
      host="melbourne"
      targets={[targets[0], { ...targets[2], assigned_count: 8 }]}
      count={1}
      current={current}
      placements={[]}
      pending={false}
      onSave={vi.fn()}
      onCancel={vi.fn()}
    />,
  );
  const input = screen.getByRole("combobox", { name: "Seva area" });
  expect(input).toHaveAccessibleDescription(
    "Current allocation · Full (unchanged)",
  );
  expect(screen.getByRole("button", { name: "Save changes" })).toBeEnabled();
  await user.click(screen.getByRole("button", { name: "Show seva areas" }));
  await user.click(
    await screen.findByRole("option", {
      name: /Transport.*31 places left after allocation/i,
    }),
  );
  expect(input).toHaveAccessibleDescription(
    "32 places left · 31 places left after allocation",
  );
});
