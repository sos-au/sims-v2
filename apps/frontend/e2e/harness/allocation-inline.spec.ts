import { expect, test } from "@playwright/test";
import { mockAllocationRoster } from "./fixtures/mock-allocation-roster";

test("opens the applicant's area editor and writes only on Save", async ({
  page,
  baseURL,
}) => {
  const path = "Master Tour / Transport / Pickup";
  const url = await mockAllocationRoster(page, baseURL!, {
    targets: [
      {
        id: "desk",
        label: "Master Tour / Hall / Welcome desk",
        required_count: 5,
        assigned_count: 0,
      },
      { id: "pickup", label: path, required_count: 4, assigned_count: 1 },
    ],
    assignments: [
      {
        id: "placement-1",
        submission_id: "1",
        display_name: "Applicant 1",
        source_centre_name: "Melbourne",
        sevadar_id: null,
        target_id: "pickup",
        target_label: path,
        role: "SEVADAR",
        notes: "Existing note",
        eligible: true,
        version: 7,
      },
    ],
  });
  const changes: { method: string; body: unknown; path: string }[] = [];
  await page.route("**/api/v1/auth/csrf", (route) =>
    route.fulfill({ json: { csrf_token: "synthetic" } }),
  );
  await page.route("**/scroll-test/assignments**", (route) => {
    const request = route.request();
    changes.push({
      method: request.method(),
      path: new URL(request.url()).pathname,
      body: request.postDataJSON(),
    });
    return route.fulfill({ status: 204 });
  });
  await page.goto(url);

  const applicantCell = page
    .getByText("Applicant 2", { exact: true })
    .locator("xpath=ancestor::tr")
    .locator("td")
    .last();
  await expect(applicantCell).toBeVisible();
  const manageNew = applicantCell.getByRole("button", {
    name: "Manage allocation for Applicant 2",
    exact: true,
  });
  if (await manageNew.isVisible()) await manageNew.click();
  await applicantCell
    .getByRole("button", { name: "Assign seva to Applicant 2", exact: true })
    .click();
  const draft = page.getByRole("form", {
    name: "Assign seva to Applicant 2",
  });
  await expect(draft).toBeVisible();
  await page
    .getByRole("listbox", { name: "Seva areas" })
    .getByRole("option", { name: /^Welcome desk/ })
    .click();
  await draft
    .getByRole("combobox", { name: "Seva role" })
    .selectOption("THIRD_INCHARGE");
  for (const element of [
    draft.getByRole("combobox", { name: "Seva area" }),
    draft.getByRole("combobox", { name: "Seva role" }),
    draft.getByRole("button", { name: "Assign seva", exact: true }),
  ]) {
    await expect(element).toBeInViewport();
  }
  await draft.getByRole("button", { name: "Cancel" }).click();
  await expect(draft).toHaveCount(0);
  expect(changes).toEqual([]);

  const savedCell = page
    .getByText("Applicant 1", { exact: true })
    .locator("xpath=ancestor::tr")
    .locator("td")
    .last();
  const manageSaved = savedCell.getByRole("button", {
    name: "Edit allocation for Applicant 1",
    exact: true,
  });
  if (await manageSaved.isVisible()) await manageSaved.click();
  const saved = savedCell.getByRole("group", {
    name: `Saved allocation: ${path}`,
  });
  await expect(saved.getByText("Pickup", { exact: true })).toBeVisible();
  await expect(saved.getByText("Sevadar", { exact: true })).toBeVisible();
  await expect(saved.getByRole("combobox")).toHaveCount(0);
  const editButton = saved.getByRole("button", {
    name: `Edit ${path} for Applicant 1`,
  });
  await expect(editButton).toHaveText("Edit");
  await editButton.click();
  const edit = page.getByRole("form", {
    name: "Edit allocation for Applicant 1",
  });
  await expect(edit.getByRole("combobox", { name: "Seva role" })).toHaveValue(
    "SEVADAR",
  );
  await edit
    .getByRole("combobox", { name: "Seva role" })
    .selectOption("HEAD_SEVADAR");
  expect(changes).toEqual([]);
  await edit.getByRole("button", { name: "Save changes" }).click();
  await expect(edit).toHaveCount(0);
  expect(changes).toEqual([
    {
      method: "PUT",
      path: "/api/v1/tour-eoi/allocation/melbourne/scroll-test/assignments/placement-1",
      body: {
        target_id: "pickup",
        notes: "Existing note",
        role: "HEAD_SEVADAR",
        version: 7,
      },
    },
  ]);
});
