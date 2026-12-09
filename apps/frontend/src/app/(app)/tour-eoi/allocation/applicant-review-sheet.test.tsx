import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  render,
  screen,
  within,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import { ApplicantReviewProvider } from "./applicant-review-sheet";
import { ReviewRow } from "./roster-review";
import { RosterPlacementControls } from "./roster-placement-controls";

afterEach(cleanup);

const person: TourAllocationWorkspace["candidates"][number] = {
  submission_id: "review-a",
  display_name: "Sample Applicant",
  identity_mode: "verified",
  sevadar_id: "sample",
  source_centre_id: "mel",
  source_centre_name: "Melbourne",
  external_reference_id: null,
  age: 32,
  phone_number: "synthetic-phone",
  availability: "partial",
  available_dates: ["2027-04-17"],
  unavailable_dates: ["2027-04-18"],
  attendance_12m: 4,
  existing_seva: [
    {
      area: "Ushering",
      category: "Satsang",
      sub_area: "Inside Ushering",
      role: "SEVADAR",
    },
  ],
  tour_seva_history: [{ area: "Audio", year: 2026 }],
};
const guest: typeof person = {
  ...person,
  display_name: "Sample Guest",
  identity_mode: "guest",
  submission_id: "review-b",
  sevadar_id: null,
};

function setup() {
  render(
    <ApplicantReviewProvider>
      <table>
        <tbody>
          {[person, guest].map((c) => (
            <ReviewRow
              key={c.submission_id}
              candidate={c}
              host="melbourne"
              placements={
                c === person
                  ? [
                      {
                        id: "review-plan",
                        submission_id: c.submission_id,
                        sevadar_id: c.sevadar_id,
                        display_name: c.display_name,
                        source_centre_name: "Melbourne",
                        target_id: "tour-desk",
                        target_label: "Master Tour / Hall / Welcome desk",
                        role: "THIRD_INCHARGE",
                        notes: "",
                        eligible: true,
                        version: 1,
                      },
                    ]
                  : []
              }
              profileHref={c === person ? "/sevadars/sample" : undefined}
              attendanceLabel="Attendance (last 6 months)"
              disabled={false}
              selectionAtLimit={false}
              checked={false}
              onCheck={() => {}}
              allocationControls={null}
            />
          ))}
        </tbody>
      </table>
    </ApplicantReviewProvider>,
  );
}

it("reviews the selected person's roster details and returns keyboard focus without navigating away", async () => {
  setup();
  const user = userEvent.setup();
  const trigger = screen.getByRole("button", {
    name: "Review applicant: Sample Applicant",
  });
  await user.click(trigger);
  const dialog = within(
    await screen.findByRole("dialog", { name: "Sample Applicant" }),
  );
  expect(dialog.getByText("Available on: 17 Apr 2027")).toBeVisible();
  expect(dialog.getByText("Unavailable: 18 Apr 2027")).toBeVisible();
  expect(dialog.getByText("Welcome desk · Third IC")).toBeVisible();
  expect(
    dialog.getByRole("heading", { name: "Attendance (last 6 months)" }),
  ).toBeVisible();
  expect(dialog.getByText("4 days")).toBeVisible();
  expect(dialog.getByText("Inside Ushering (Sunday)")).toBeVisible();
  expect(dialog.getByText("Audio (2026)")).toBeVisible();
  expect(
    dialog.getByRole("link", { name: "Open SIMS profile" }),
  ).toHaveAttribute("href", "/sevadars/sample");
  await user.keyboard("{Escape}");
  await waitFor(() => expect(trigger).toHaveFocus());
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("respects missing profile access and never shows linked history for an unmatched guest", async () => {
  setup();
  await userEvent.click(
    screen.getByRole("button", { name: "Review applicant: Sample Guest" }),
  );
  const dialog = within(
    await screen.findByRole("dialog", { name: "Sample Guest" }),
  );
  expect(dialog.queryByRole("link")).not.toBeInTheDocument();
  expect(dialog.getByText(/No local SIMS match/)).toBeVisible();
  expect(dialog.getByText("review-b")).toBeVisible();
  expect(dialog.getByText("Unassigned")).toBeVisible();
  expect(dialog.queryByText("Audio (2026)")).not.toBeInTheDocument();
  expect(
    dialog.queryByText("Inside Ushering (Sunday)"),
  ).not.toBeInTheDocument();
  expect(dialog.queryByText("4 days")).not.toBeInTheDocument();
});

it("dismisses with the visible Close control and restores the invoking row", async () => {
  setup();
  const user = userEvent.setup();
  const trigger = screen.getByRole("button", {
    name: "Review applicant: Sample Guest",
  });
  await user.click(trigger);
  const dialog = await screen.findByRole("dialog", { name: "Sample Guest" });
  expect(dialog.closest(".MuiDrawer-root")?.parentElement).toBe(document.body);
  await user.click(within(dialog).getByRole("button", { name: "Close" }));
  await waitFor(() => expect(trigger).toHaveFocus());
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

function compactCard(withPlacements: boolean) {
  const onOpen = vi.fn();
  const onMatch = vi.fn();
  const candidate = withPlacements
    ? person
    : { ...guest, availability: "unknown" };
  const placements: TourAllocationWorkspace["assignments"] = withPlacements
    ? ["Welcome desk", "Housekeeping / Caretaker"].map((leaf, i) => ({
        id: `plan-${i}`,
        submission_id: candidate.submission_id,
        sevadar_id: candidate.sevadar_id,
        display_name: candidate.display_name,
        source_centre_name: "Melbourne",
        target_id: `target-${i}`,
        target_label: `Master Tour / Hall / ${leaf}`,
        sub_area_name: leaf,
        role: "SEVADAR",
        eligible: true,
        version: 1,
        notes: "",
      }))
    : [];
  render(
    <ApplicantReviewProvider>
      <table>
        <tbody>
          <ReviewRow
            candidate={candidate}
            host="melbourne"
            placements={placements}
            attendanceLabel="Attendance"
            checked={false}
            disabled={false}
            selectionAtLimit={false}
            onCheck={() => {}}
            onFindMatch={withPlacements ? undefined : onMatch}
            allocationControls={
              <RosterPlacementControls
                host="melbourne"
                name={candidate.display_name}
                placements={placements}
                disabled={false}
                removalPending={false}
                onOpen={onOpen}
              />
            }
          />
        </tbody>
      </table>
    </ApplicantReviewProvider>,
  );
  const summary = screen
    .getByRole("row")
    .querySelector("[data-roster-compact-summary]");
  return { onOpen, onMatch, summary };
}

it("summarises every allocated sub-area and discloses the same inline controls without moving focus", async () => {
  const { onOpen, summary } = compactCard(true);
  const disclosure = screen.getByRole("button", {
    name: "Edit allocation for Sample Applicant",
  });
  const controls = document.getElementById(
    disclosure.getAttribute("aria-controls")!,
  )!;
  const user = userEvent.setup();
  expect(summary).toHaveTextContent(
    "Welcome desk (Sevadar) · Housekeeping / Caretaker (Sevadar)",
  );
  expect(disclosure).toHaveAttribute("aria-expanded", "false");
  expect(controls).toHaveAttribute("data-expanded", "false");
  const edit = within(controls).getByRole("button", {
    name: /Edit Master Tour \/ Hall \/ Welcome desk/,
  });
  disclosure.focus();
  await user.keyboard("{Enter}");
  expect(disclosure).toHaveFocus();
  expect(disclosure).toHaveAttribute("aria-expanded", "true");
  expect(controls).toHaveAttribute("data-expanded", "true");
  expect(controls.contains(edit)).toBe(true);
  expect(
    within(controls).getAllByRole("button", { name: /Edit Master Tour/ }),
  ).toHaveLength(2);
  expect(within(controls).queryByRole("combobox")).toBeNull();
  expect(onOpen).not.toHaveBeenCalled();
  await user.keyboard(" ");
  expect(disclosure).toHaveFocus();
  expect(controls).toHaveAttribute("data-expanded", "false");
});

it("keeps matching and review available for an unassigned guest without claiming availability", async () => {
  const { onMatch, onOpen, summary } = compactCard(false);
  expect(summary).toHaveTextContent("Unassigned");
  expect(screen.getByText("Not recorded")).toBeInTheDocument();
  const assign = screen.getByRole("button", {
    name: "Assign seva to Sample Guest",
  });
  expect(assign.closest("[data-roster-row-controls]")).toHaveAttribute(
    "data-expanded",
    "true",
  );
  await userEvent.click(assign);
  expect(onOpen).toHaveBeenCalledWith(assign);
  await userEvent.click(
    screen.getByRole("button", { name: "Find match for Sample Guest" }),
  );
  expect(onMatch).toHaveBeenCalledTimes(1);
  await userEvent.click(
    screen.getByRole("button", { name: "Review applicant: Sample Guest" }),
  );
  const dialog = within(
    await screen.findByRole("dialog", { name: "Sample Guest" }),
  );
  expect(dialog.getByText("Not recorded")).toBeVisible();
  expect(dialog.getByText(/No local SIMS match/)).toBeVisible();
});
