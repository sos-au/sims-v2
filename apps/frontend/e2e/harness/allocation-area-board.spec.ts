import { expect, test } from "@playwright/test";
import type { TourAllocationWorkspace } from "../../src/lib/api-types";
import { mockAllocationRoster } from "./fixtures/mock-allocation-roster";

test("assigns two applicants from an area and keeps the planner on its updated card", async ({
  page,
  baseURL,
}) => {
  const target = {
    id: "desk",
    label: "Welcome Desk",
    required_count: 2,
    assigned_count: 0,
  };
  const assignments: TourAllocationWorkspace["assignments"] = [];
  const url = await mockAllocationRoster(page, baseURL!, {
    targets: [target],
    assignments,
  });
  const writes: unknown[] = [];
  await page.route("**/api/v1/auth/csrf", (r) =>
    r.fulfill({ json: { csrf_token: "synthetic" } }),
  );
  await page.route("**/scroll-test/assignments/bulk", (r) => {
    const body = r.request().postDataJSON();
    writes.push(body);
    for (const id of body.submission_ids) {
      assignments.push({
        id: "saved-" + id,
        submission_id: id,
        sevadar_id: null,
        display_name: "Applicant " + id,
        source_centre_name: "Melbourne",
        target_id: target.id,
        target_label: target.label,
        notes: body.notes,
        role: body.role,
        version: 1,
        eligible: true,
      });
      target.assigned_count++;
    }
    return r.fulfill({ status: 204 });
  });
  await page.goto(url);
  const board = page.getByRole("tab", { name: "Area board" });
  await board.click();
  const open = page.getByRole("button", {
    name: "Assign people to Welcome Desk",
  });
  await open.click();
  const dialog = page.getByRole("dialog", {
    name: "Assign people to Welcome Desk",
  });
  const search = dialog.getByRole("searchbox", { name: "Search applicants" });
  for (const id of [21, 36]) {
    await search.fill("Applicant " + id);
    await dialog
      .getByRole("checkbox", { name: new RegExp("Applicant " + id + "\\b") })
      .check();
  }
  await dialog
    .getByRole("combobox", { name: "Seva role" })
    .selectOption("THIRD_INCHARGE");
  await dialog
    .getByLabel("Allocation notes (optional)")
    .fill("Synthetic setup");
  expect(writes).toEqual([]);
  await dialog.getByRole("button", { name: "Assign 2 people" }).click();
  await expect(dialog).toHaveCount(0);
  expect(writes).toEqual([
    {
      target_id: "desk",
      submission_ids: ["21", "36"],
      role: "THIRD_INCHARGE",
      notes: "Synthetic setup",
    },
  ]);
  await expect(board).toHaveAttribute("aria-selected", "true");
  const card = page.getByRole("region", { name: "Demand met" });
  const team = card.getByRole("button", { name: "View team for Welcome Desk" });
  await expect(team).toBeVisible();
  await expect(open).toBeFocused();
  await open.click();
  await search.fill("Applicant 42");
  await dialog.getByRole("checkbox", { name: /Applicant 42\b/ }).check();
  await expect(dialog.getByRole("status")).toHaveText(
    "Over demand by 1: 3 allocated after saving, 2 requested. To stay within demand, remove 1 person.",
  );
  await expect(
    dialog.getByRole("button", { name: "Assign 1 person" }),
  ).toBeEnabled();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  expect(writes).toHaveLength(1);
  await team.click();
  await expect(
    page
      .getByRole("table", { name: "Saved allocations" })
      .getByText("Applicant 36", { exact: true }),
  ).toBeVisible();
});
