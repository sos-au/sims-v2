import { expect, test } from "@playwright/test";
import { mockAllocationRoster } from "./fixtures/mock-allocation-roster";

test("hiding a roster column keeps applicant selection and allocation controls intact", async ({
  page,
  baseURL,
}, testInfo) => {
  test.skip(
    testInfo.project.name !== "chromium-desktop",
    "Desktop table preferences",
  );
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(
    await mockAllocationRoster(page, baseURL!, {
      targets: [
        { id: "hall", label: "Hall", required_count: 10, assigned_count: 0 },
      ],
    }),
  );
  const pageToggle = page.getByRole("checkbox", {
    name: "Select this page",
    exact: true,
  });
  const toolbar = page.getByRole("group", { name: "Roster selection" });
  await expect(toolbar).toHaveCount(0);
  const table = page.getByRole("table", { name: "Eligible EOI roster" });
  const first = table.locator("tbody tr").first();
  await first.getByRole("checkbox").check();
  await expect(pageToggle).toHaveJSProperty("indeterminate", true);
  await expect(toolbar.getByText("1 selected")).toBeVisible();

  const columns = page.getByRole("button", { name: "Columns", exact: true });
  await columns.click();
  await page.getByRole("menuitemcheckbox", { name: "Current seva" }).click();
  await page.keyboard.press("Escape");
  await expect(first.locator('[data-roster-column="current"]')).toBeHidden();
  await expect(first.locator('[data-roster-column="applicant"]')).toBeVisible();
  await expect(
    first.locator('[data-roster-column="allocation"]'),
  ).toBeVisible();
  await expect(first.getByRole("checkbox")).toBeChecked();
  await expect(
    toolbar.getByRole("button", { name: "Assign selected" }),
  ).toBeEnabled();

  await toolbar.getByRole("button", { name: "Clear selection" }).click();
  await expect(toolbar).toHaveCount(0);
  await page.reload();
  await expect(first).toBeVisible();
  await expect(first.locator('[data-roster-column="current"]')).toBeHidden();
  await columns.click();
  await page.getByRole("menuitem", { name: "Restore defaults" }).click();
  await expect(first.locator('[data-roster-column="current"]')).toBeVisible();
});

test("stacked applicant cards expose a single page checkbox", async ({
  page,
  baseURL,
}, testInfo) => {
  test.skip(testInfo.project.name !== "chromium-mobile", "Mobile cards");
  await page.goto(
    await mockAllocationRoster(page, baseURL!, {
      targets: [
        { id: "hall", label: "Hall", required_count: 10, assigned_count: 0 },
      ],
    }),
  );
  const checkbox = page.getByRole("checkbox", {
    name: "Select this page",
    exact: true,
  });
  await expect(checkbox).toHaveCount(1);
  await checkbox.check();
  await expect(
    page.getByRole("group", { name: "Roster selection" }),
  ).toContainText("100 selected");
  await checkbox.uncheck();
  await expect(
    page.getByRole("group", { name: "Roster selection" }),
  ).toHaveCount(0);
});
