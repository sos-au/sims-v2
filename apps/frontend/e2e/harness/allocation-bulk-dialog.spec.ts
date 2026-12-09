import { expect, test } from "@playwright/test";
import { mockAllocationRoster } from "./fixtures/mock-allocation-roster";

test("bulk review keeps the selection and the planner's place deep in the roster", async ({
  page,
  baseURL,
}, testInfo) => {
  test.skip(
    testInfo.project.name !== "chromium-desktop",
    "Desktop sticky selection toolbar",
  );
  await page.setViewportSize({ width: 1440, height: 800 });
  await page.goto(
    await mockAllocationRoster(page, baseURL!, {
      targets: [
        { id: "hall", label: "Hall", required_count: 10, assigned_count: 0 },
      ],
    }),
  );
  const scroll = page.locator(".content");
  const first = page.getByRole("checkbox", {
    name: "Select Applicant 70",
    exact: true,
  });
  await first.evaluate((el) => el.scrollIntoView({ block: "center" }));
  await first.check();
  await page
    .getByRole("checkbox", { name: "Select Applicant 71", exact: true })
    .check();
  const toolbar = page.getByRole("group", { name: "Roster selection" });
  const assign = toolbar.getByRole("button", { name: "Assign selected" });
  const offset = await scroll.evaluate((el) => el.scrollTop);
  expect(offset).toBeGreaterThan(1000);
  await expect(assign).toBeInViewport();
  await assign.click();
  const dialog = page.getByRole("dialog", {
    name: "Assign selected applicants",
  });
  await expect(dialog.getByText("Assign seva to 2 selected")).toBeVisible();
  await expect(
    dialog.getByRole("button", { name: "Assign seva" }),
  ).toBeDisabled();
  await dialog.getByRole("combobox", { name: "Seva area" }).click();
  await page
    .getByRole("option", { name: /^Hall.*8 places left after allocation/ })
    .click();
  await expect(
    dialog.getByRole("button", { name: "Assign seva" }),
  ).toBeEnabled();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(assign).toBeFocused();
  await expect(first).toBeChecked();
  expect(
    Math.abs(offset - (await scroll.evaluate((el) => el.scrollTop))),
  ).toBeLessThanOrEqual(2);
});
