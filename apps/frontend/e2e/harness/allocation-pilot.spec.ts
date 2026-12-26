import { expect, test } from "@playwright/test";
import type { TourAllocationWorkspace } from "../../src/lib/api-types";
import { mockAllocationRoster } from "./fixtures/mock-allocation-roster";

test("filter by day, review an applicant and allocate without leaving the roster", async ({
  page,
  baseURL,
  isMobile,
}) => {
  const day = "2027-04-17";
  const target = {
    id: "welcome",
    label: "Master Tour / Front of House / Welcome desk",
    required_count: 4,
    assigned_count: 0,
  };
  const assignments: TourAllocationWorkspace["assignments"] = [];
  const url = await mockAllocationRoster(
    page,
    baseURL!,
    {
      targets: [target],
      assignments,
      availability_dates: [day, "2027-04-18"],
    },
    { "2": [day], "3": [day], "4": ["2027-04-18"] },
  );
  await page.route("**/api/v1/auth/csrf", (r) =>
    r.fulfill({ json: { csrf_token: "synthetic" } }),
  );
  await page.route("**/scroll-test/assignments", (r) => {
    const { submission_id, target_id, role, notes } = r
      .request()
      .postDataJSON();
    assignments.push({
      id: "pilot-placement",
      submission_id,
      target_id,
      role,
      notes,
      display_name: `Applicant ${submission_id}`,
      source_centre_name: "Melbourne",
      sevadar_id: null,
      target_label: target.label,
      eligible: true,
      version: 1,
    });
    target.assigned_count++;
    return r.fulfill({ status: 204 });
  });
  await page.goto(url);
  await page.getByRole("button", { name: "Unassigned", exact: true }).click();
  if (isMobile) {
    await page
      .getByRole("button", { name: "Filters (1)", exact: true })
      .click();
  }
  await page.getByRole("combobox", { name: "Available on" }).selectOption(day);
  if (isMobile) {
    await page
      .getByRole("button", { name: "Show results", exact: true })
      .click();
  }
  const inlineAction = (id: number) =>
    page.getByRole("button", {
      name: `Assign seva to Applicant ${id}`,
      exact: true,
    });
  const manage = (id: number) =>
    page.getByRole("button", {
      name: `Manage allocation for Applicant ${id}`,
      exact: true,
    });
  const compact = await manage(2).isVisible();
  const action = compact ? manage : inlineAction;
  await expect(action(4)).toHaveCount(0);
  await expect(action(3)).toBeVisible();
  const review = page.getByRole("button", {
    name: "Review applicant: Applicant 2",
    exact: true,
  });
  await review.click();
  const sheet = page.getByRole("dialog", { name: "Applicant 2", exact: true });
  await expect(sheet).toBeVisible();
  await sheet.getByRole("button", { name: "Close", exact: true }).click();
  await expect(sheet).not.toBeVisible();
  await expect(review).toBeFocused();
  if (compact) await manage(2).click();
  await inlineAction(2).click();
  const draft = page.getByRole("form", { name: "Assign seva to Applicant 2" });
  await page
    .getByRole("listbox", { name: "Seva areas" })
    .getByRole("option", { name: /^Welcome desk/ })
    .click();
  await draft
    .getByRole("combobox", { name: "Seva role" })
    .selectOption("THIRD_INCHARGE");
  expect(assignments).toHaveLength(0);
  await draft.getByRole("button", { name: "Assign seva", exact: true }).click();
  await expect(action(2)).toHaveCount(0);
  expect(assignments).toHaveLength(1);
  expect(assignments[0]).toMatchObject({
    submission_id: "2",
    target_id: "welcome",
    role: "THIRD_INCHARGE",
  });
  await expect(action(3)).toBeInViewport();
  await expect(page).toHaveURL(new RegExp(url + "$"));
  if (isMobile) {
    await page
      .getByRole("button", { name: "Filters (2)", exact: true })
      .click();
  }
  await expect(
    page.getByRole("combobox", { name: "Available on" }),
  ).toHaveValue(day);
});
