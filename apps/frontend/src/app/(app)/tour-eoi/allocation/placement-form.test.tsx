import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { PlacementForm } from "./placement-form";
import type { TourAllocationWorkspace } from "@/lib/api-types";

afterEach(cleanup);

const targets = [
  { id: "bus", label: "Transport", required_count: 40, assigned_count: 8 },
  { id: "hall", label: "Hall", required_count: 10, assigned_count: 3 },
  { id: "store", label: "Store", required_count: 8, assigned_count: 4 },
];

function previewFixtures() {
  type Person = TourAllocationWorkspace["candidates"][number];
  const identities = [
    ["first", "F"],
    ["second", "M"],
    ["guest", null],
  ] as const;
  const people: Person[] = identities.map(([submission_id, gender]) => ({
    submission_id,
    display_name: "Test applicant",
    gender,
    sevadar_id: gender ? submission_id : null,
    source_centre_name: "Melbourne",
    source_centre_id: "mel",
    identity_mode: gender ? "verified" : "guest",
    external_reference_id: null,
    availability: "yes",
    unavailable_dates: [],
  }));
  const assignments: TourAllocationWorkspace["assignments"] = [
    {
      submission_id: "first",
      sevadar_id: "first",
      id: "existing",
      display_name: "Test applicant",
      target_id: "hall",
      target_label: "Hall",
      source_centre_name: "Melbourne",
      role: "SEVADAR",
      notes: "",
      version: 1,
      eligible: true,
    },
  ];
  return {
    assignments,
    candidateById: new Map(people.map((p) => [p.submission_id, p])),
    pickedSubmissionIds: ["second", "guest"],
  };
}

it("opens and focuses the inline picker, searches the full path and saves only the chosen sub-area and role on submit", async () => {
  const user = userEvent.setup();
  const onSave = vi.fn();
  render(
    <PlacementForm
      host="melbourne"
      inline
      openAreaOnMount
      initialRole="THIRD_INCHARGE"
      targets={[
        {
          id: "house",
          label: "Master Tour / Cleaning / Toilets / Caretaker",
          sub_area_name: "Toilets / Caretaker",
          required_count: 2,
          assigned_count: 0,
        },
      ]}
      count={1}
      placements={[]}
      pending={false}
      onSave={onSave}
      onCancel={vi.fn()}
    />,
  );
  const area = screen.getByRole("combobox", { name: "Seva area" });
  expect(area).toHaveFocus();
  expect(area).toHaveAttribute("aria-expanded", "true");
  await user.type(area, "cleaning");
  await user.click(
    await screen.findByRole("option", {
      name: /Toilets \/ Caretaker.*Master Tour \/ Cleaning/,
    }),
  );
  expect(area).toHaveValue("Toilets / Caretaker");
  expect(onSave).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Assign seva" }));
  expect(onSave).toHaveBeenCalledExactlyOnceWith("house", "", "THIRD_INCHARGE");
});

it("lets a planner type over the saved inline area without discarding the saved note or role", async () => {
  const user = userEvent.setup();
  const onSave = vi.fn();
  render(
    <PlacementForm
      inline
      openAreaOnMount
      host="melbourne"
      current={{
        ...previewFixtures().assignments[0],
        role: "SECONDARY",
        notes: "After lunch",
      }}
      count={1}
      placements={[]}
      targets={targets}
      pending={false}
      onSave={onSave}
      onCancel={vi.fn()}
    />,
  );
  expect(screen.getByRole("combobox", { name: "Seva area" })).toHaveValue(
    "Hall",
  );
  await user.keyboard("trans");
  expect(screen.getByRole("combobox", { name: "Seva area" })).toHaveValue(
    "trans",
  );
  await user.click(
    await screen.findByRole("option", { name: /Transport.*places left/ }),
  );
  expect(onSave).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Save changes" }));
  expect(onSave).toHaveBeenCalledExactlyOnceWith(
    "bus",
    "After lunch",
    "SECONDARY",
  );
});

it("shows the before and after team for a usable area and recomputes when the area or selection changes", async () => {
  const user = userEvent.setup();
  const teamPreview = previewFixtures();
  const props = {
    host: "melbourne" as const,
    targets,
    count: 2,
    placements: [],
    pending: false,
    onSave: vi.fn(),
    onCancel: vi.fn(),
    teamPreview,
  };
  const form = render(<PlacementForm {...props} />);
  const region = () =>
    screen.getByRole("region", { name: "Projected area team" });
  const entry = (label: string) =>
    within(region()).getByText(label).parentElement;
  expect(
    screen.queryByRole("region", { name: "Projected area team" }),
  ).toBeNull();
  form.rerender(<PlacementForm {...props} initialTargetId="hall" />);
  expect(entry("Female")).toHaveTextContent("1 → 1");
  expect(entry("Male")).toHaveTextContent("0 → 1");
  expect(entry("Unknown")).toHaveTextContent("0 → 1");
  await user.click(screen.getByRole("button", { name: "Show seva areas" }));
  await user.click(
    await screen.findByRole("option", { name: /Transport.*32 places left/i }),
  );
  expect(entry("Female")).toHaveTextContent("0 → 0");
  expect(entry("Male")).toHaveTextContent("0 → 1");
  form.rerender(
    <PlacementForm
      {...props}
      count={1}
      teamPreview={{ ...teamPreview, pickedSubmissionIds: ["guest"] }}
    />,
  );
  expect(entry("Male")).toHaveTextContent("0 → 0");
  expect(entry("Unknown")).toHaveTextContent("0 → 1");
  form.rerender(
    <PlacementForm
      {...props}
      count={0}
      teamPreview={{ ...teamPreview, pickedSubmissionIds: [] }}
    />,
  );
  expect(
    screen.queryByRole("region", { name: "Projected area team" }),
  ).toBeNull();
});

it("forecasts over demand but not duplicates or disabled saves", () => {
  const teamPreview = previewFixtures();
  const props = {
    host: "melbourne" as const,
    targets,
    count: 2,
    placements: [],
    pending: false,
    onSave: vi.fn(),
    onCancel: vi.fn(),
    initialTargetId: "hall",
    teamPreview,
  };
  const form = render(<PlacementForm {...props} saveDisabled />);
  function blocked() {
    expect(screen.getByRole("button", { name: "Assign seva" })).toBeDisabled();
    expect(
      screen.queryByRole("region", { name: "Projected area team" }),
    ).toBeNull();
  }
  blocked();
  form.rerender(
    <PlacementForm
      {...props}
      targets={[{ ...targets[1], assigned_count: 10 }]}
    />,
  );
  expect(screen.getByRole("alert")).toHaveTextContent("Over demand by 2");
  expect(
    screen.getByRole("region", { name: "Projected area team" }),
  ).toBeVisible();
  form.rerender(
    <PlacementForm {...props} placements={teamPreview.assignments} />,
  );
  blocked();
  form.rerender(
    <PlacementForm
      {...props}
      current={teamPreview.assignments[0]}
      initialTargetId="bus"
    />,
  );
  expect(
    screen.getByRole("combobox", { name: "Seva area" }),
  ).toHaveAccessibleDescription(/Current allocation/);
  expect(
    screen.queryByRole("region", { name: "Projected area team" }),
  ).toBeNull();
});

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
  ).not.toHaveAttribute("aria-disabled", "true");
  await user.click(available);
  expect(input).toHaveAccessibleDescription(
    "32 places left · 25 places left after allocation",
  );
  expect(screen.getByRole("button", { name: "Assign seva" })).toBeEnabled();
  rerender(<PlacementForm {...props} count={33} />);
  expect(input).toHaveAccessibleDescription(
    /Over demand by 1: 41 allocated after saving, 40 requested\. To stay within demand, remove 1 person\./,
  );
  expect(props.onSave).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Assign seva" }));
  expect(props.onSave).toHaveBeenCalledExactlyOnceWith("bus", "", "SEVADAR");
  rerender(<PlacementForm {...props} count={32} />);
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getByRole("button", { name: "Assign seva" })).toBeEnabled();
});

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

it("doesn't count the same person's place twice when editing a full area", async () => {
  const user = userEvent.setup();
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
    "Current allocation · Demand met (unchanged)",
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

it("keeps Save changes when an edit moves a person into an area over demand", async () => {
  const user = userEvent.setup();
  render(
    <PlacementForm
      host="melbourne"
      targets={[{ ...targets[1], assigned_count: 10 }, targets[2]]}
      count={1}
      current={current}
      placements={[]}
      pending={false}
      onSave={vi.fn()}
      onCancel={vi.fn()}
    />,
  );
  await user.click(screen.getByRole("button", { name: "Show seva areas" }));
  await user.click(
    await screen.findByRole("option", { name: /Hall.*Demand met.*over by 1/i }),
  );
  expect(
    screen.getByRole("combobox", { name: "Seva area" }),
  ).toHaveAccessibleDescription(
    "Over demand by 1: 11 allocated after saving, 10 requested. To stay within demand, remove 1 person.",
  );
  expect(screen.getByRole("button", { name: "Save changes" })).toBeEnabled();
});

it("gives the real reason when every area already has the selected people", () => {
  const placed = (target_id: string) => ({
    ...current,
    id: "p-" + target_id,
    target_id,
  });
  const props = {
    host: "melbourne" as const,
    targets: [targets[1], targets[2]],
    placements: [placed("hall"), placed("store")],
    pending: false,
    onSave: vi.fn(),
    onCancel: vi.fn(),
  };
  const { rerender } = render(<PlacementForm {...props} count={1} />);
  expect(
    screen.getByText("This person already has an allocation in every area."),
  ).toBeVisible();
  rerender(<PlacementForm {...props} count={2} />);
  expect(
    screen.getByText(
      "Every area already has someone from this selection. Try a smaller selection.",
    ),
  ).toBeVisible();
});
