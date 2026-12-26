import { expect, test } from "@playwright/test";
import type { TourAllocationWorkspace } from "../../src/lib/api-types";
import { mockAllocationRoster } from "./fixtures/mock-allocation-roster";

test("a long allocation roster scrolls below the top bar, not the whole window", async ({
  page,
  baseURL,
}, testInfo) => {
  test.skip(
    testInfo.project.name !== "chromium-desktop",
    "Desktop sidebar layout",
  );
  await page.setViewportSize({ width: 1440, height: 650 });
  await page.goto(await mockAllocationRoster(page, baseURL!));
  const lastApplicant = page.getByText("Applicant 100", { exact: true });
  await expect(lastApplicant).toBeAttached();
  const nav = page.locator(".sidebar nav");
  const content = page.locator(".content");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollHeight - innerHeight,
    ),
  ).toBeLessThanOrEqual(1);
  expect(
    await nav.evaluate((el) => el.scrollHeight - el.clientHeight),
  ).toBeGreaterThan(0);
  expect(
    await content.evaluate((el) => el.scrollHeight - el.clientHeight),
  ).toBeGreaterThan(0);

  await content.evaluate((el) => el.scrollTo(0, el.scrollHeight));
  await expect(lastApplicant).toBeInViewport();
  await expect(page.locator(".topbar")).toBeInViewport();
  await nav.evaluate((el) => el.scrollTo(0, el.scrollHeight));
  await expect(nav.getByRole("link").last()).toBeInViewport();
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
});

for (const unassignedOnly of [false, true]) {
  test(`assigning deep in the roster keeps your place (${unassignedOnly ? "Unassigned filter" : "all applicants"})`, async ({
    page,
    baseURL,
  }, testInfo) => {
    test.skip(testInfo.project.name !== "chromium-desktop", "Desktop roster");
    await page.setViewportSize({ width: 1440, height: 800 });
    const target = {
      id: "desk",
      label: "Master Tour / Hall / Welcome desk",
      required_count: 8,
      assigned_count: 0,
    };
    const assignments: TourAllocationWorkspace["assignments"] = [];
    const url = await mockAllocationRoster(page, baseURL!, {
      targets: [target],
      assignments,
    });
    await page.route("**/api/v1/auth/csrf", (route) =>
      route.fulfill({ json: { csrf_token: "synthetic" } }),
    );
    await page.route("**/scroll-test/assignments", (route) => {
      const { submission_id, target_id, notes, role } = route
        .request()
        .postDataJSON();
      assignments.push({
        id: "new-placement",
        submission_id,
        target_id,
        notes,
        role,
        display_name: `Applicant ${submission_id}`,
        source_centre_name: "Melbourne",
        sevadar_id: null,
        target_label: target.label,
        eligible: true,
        version: 1,
      });
      target.assigned_count++;
      return route.fulfill({ status: 204 });
    });
    await page.goto(url);
    if (unassignedOnly) {
      await page
        .getByRole("button", { name: "Unassigned", exact: true })
        .click();
    }
    const rowFor = (id: number) =>
      page
        .getByText(`Applicant ${id}`, { exact: true })
        .locator("xpath=ancestor::tr");
    const row = rowFor(70);
    const next = rowFor(71);
    const content = page.locator(".content");
    await row.evaluate((el) => el.scrollIntoView({ block: "center" }));
    const top = await content.evaluate((el) => el.scrollTop);
    expect(top).toBeGreaterThan(1000);
    const nextTop = () => next.evaluate((el) => el.getBoundingClientRect().top);
    const before = await nextTop();
    const rowHeight = await row.evaluate(
      (el) => el.getBoundingClientRect().height,
    );
    async function unchanged() {
      expect(Math.abs((await nextTop()) - before)).toBeLessThanOrEqual(2);
      expect(
        Math.abs((await content.evaluate((el) => el.scrollTop)) - top),
      ).toBeLessThanOrEqual(2);
    }
    await row
      .getByRole("button", { name: "Assign seva to Applicant 70", exact: true })
      .click();
    const form = page.getByRole("form", {
      name: "Assign seva to Applicant 70",
    });
    await expect(form).toBeVisible();
    await unchanged();
    await page
      .getByRole("listbox", { name: "Seva areas" })
      .getByRole("option", { name: /^Welcome desk/ })
      .click();
    await form
      .getByRole("combobox", { name: "Seva role" })
      .selectOption("THIRD_INCHARGE");
    await unchanged();
    await form
      .getByRole("button", { name: "Assign seva", exact: true })
      .click();
    await expect(form).toHaveCount(0);
    expect(assignments).toHaveLength(1);
    expect(assignments[0]).toMatchObject({
      submission_id: "70",
      target_id: "desk",
      role: "THIRD_INCHARGE",
    });
    if (unassignedOnly) {
      await expect(row).toHaveCount(0);
      await expect
        .poll(() => page.locator(":focus").getAttribute("aria-label"))
        .toMatch(/Applicant (69|71)$/);
    } else {
      await expect(
        row.getByRole("button", {
          name: `Edit ${target.label} for Applicant 70`,
          exact: true,
        }),
      ).toBeVisible();
      await expect
        .poll(() => row.evaluate((el) => el.contains(document.activeElement)))
        .toBe(true);
    }
    // A saved assignment changes that row's content (or removes the row if it
    // no longer matches the filter). The planner should still see its neighbors.
    await expect(next).toBeInViewport();
    expect(Math.abs((await nextTop()) - before)).toBeLessThanOrEqual(
      rowHeight + 2,
    );
    expect(
      Math.abs((await content.evaluate((el) => el.scrollTop)) - top),
    ).toBeLessThanOrEqual(rowHeight + 2);
  });
}
