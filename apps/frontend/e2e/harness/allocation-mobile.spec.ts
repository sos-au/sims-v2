import { expect, test, type Locator, type Page } from "@playwright/test";
import { mockAllocationRoster } from "./fixtures/mock-allocation-roster";

const area = "Ushering/Crowd Control";
const inside = "Inside Ushering";
const outside = "Outside Ushering";

async function mockRoster(page: Page, baseURL: string) {
  const url = await mockAllocationRoster(page, baseURL, {
    targets: [
      {
        id: "test-target",
        label: "Test area",
        required_count: 3,
        assigned_count: 0,
      },
    ],
    candidates: [inside, outside, "Kitchen"].map((sub_area, i) => ({
      display_name: `Test applicant ${i + 1}`,
      submission_id: `test-eoi-${i}`,
      sevadar_id: `test-sevadar-${i}`,
      external_reference_id: `test-reference-${i}`,
      source_centre_id: "mel",
      source_centre_name: "Melbourne",
      identity_mode: "verified",
      availability: "yes",
      unavailable_dates: [],
      existing_seva: [
        {
          category: "Satsang",
          area: i < 2 ? area : "Kitchen",
          sub_area,
          role: "SEVADAR",
        },
      ],
    })),
  });
  const mutations: string[] = [];
  await page.route("**/api/v1/**", (route) => {
    if (route.request().method() === "GET") return route.fallback();
    mutations.push(new URL(route.request().url()).pathname);
    return route.abort();
  });
  return { url, mutations };
}

async function expectInViewportWidth(control: Locator, width: number) {
  const box = await control.boundingBox();
  expect(box).not.toBeNull();
  expect(box!.x).toBeGreaterThanOrEqual(-1);
  expect(box!.x + box!.width).toBeLessThanOrEqual(width + 1);
}

test("filter current seva, return to the roster and select an applicant without changing their allocation", async ({
  page,
  baseURL,
  isMobile,
}) => {
  const { url, mutations } = await mockRoster(page, baseURL!);
  for (const width of isMobile ? [320, 390] : [1440]) {
    await test.step(`${width}px roster`, async () => {
      await page.setViewportSize({ width, height: isMobile ? 844 : 900 });
      await page.goto(url);
      const find = page.getByRole("region", { name: "Find people" });
      const search = find.getByRole("searchbox", { name: "Search people" });
      const toggle = find.getByRole("button", {
        name: /^Filters(?: \(\d+\))?$/,
      });
      const picker = find.getByRole("combobox", {
        name: "Current seva",
        exact: true,
      });
      const person = (index: number) =>
        page.getByRole("checkbox", {
          name: `Select Test applicant ${index}`,
          exact: true,
        });
      const leaf = (name: string) =>
        find
          .getByRole("group", { name: "Current seva sub-area" })
          .getByRole("button", { name, exact: true });

      await expect(person(3)).toBeVisible();
      await expect(search).toBeVisible();
      if (isMobile) {
        await expect(toggle).toHaveAttribute("aria-expanded", "false");
        await expect(picker).toBeHidden();
        await toggle.click();
        await expect(toggle).toHaveAttribute("aria-expanded", "true");
      } else {
        await expect(toggle).toBeHidden();
      }
      await picker.fill("outside");
      await page
        .getByRole("option", { name: `${area} (Sunday)`, exact: true })
        .click();
      await expect(person(3)).toHaveCount(0);
      if (isMobile) {
        for (const control of await find.getByRole("combobox").all()) {
          if (await control.isVisible())
            await expectInViewportWidth(control, width);
        }
        expect(
          await page.evaluate(() => document.documentElement.scrollWidth),
        ).toBeLessThanOrEqual(width + 1);
      }
      for (const name of [inside, outside, "All sub-areas"])
        await expectInViewportWidth(leaf(name), width);
      await leaf(outside).click();
      await expect(person(2)).toBeVisible();
      await expect(person(1)).toHaveCount(0);
      if (isMobile) {
        await expect(toggle).toHaveAccessibleName("Filters (1)");
        await find.getByRole("button", { name: "Show results" }).click();
        await expect(toggle).toBeFocused();
        await expect(toggle).toHaveAttribute("aria-expanded", "false");
        await expect(picker).toBeHidden();
        await expect(
          find.getByText(`Current seva: ${area} (Sunday) / ${outside}`, {
            exact: true,
          }),
        ).toBeVisible();
      }
      const row = page.getByRole("row").filter({ has: person(2) });
      const assign = row.getByRole("button", {
        name: "Assign seva to Test applicant 2",
      });
      await expectInViewportWidth(assign, width);
      if (isMobile) {
        const hit = await person(2).evaluate((el) => {
          const target = (el as HTMLInputElement).labels?.[0] ?? el;
          const { width, height } = target.getBoundingClientRect();
          return { width, height };
        });
        expect(hit.width).toBeGreaterThanOrEqual(44);
        expect(hit.height).toBeGreaterThanOrEqual(44);
        expect((await assign.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      }
      await person(2).check();
      await expect(person(2)).toBeChecked();
      await assign.click();
      await expect(
        page.getByRole("combobox", { name: "Seva area" }),
      ).toBeVisible();
      // The area picker opens with the editor. Dismiss its list before cancelling.
      await page.getByRole("combobox", { name: "Seva area" }).press("Escape");
      await page.getByRole("button", { name: "Cancel", exact: true }).click();
      if (isMobile) await toggle.click();
      await expect(leaf(outside)).toHaveAttribute("aria-pressed", "true");
      await leaf("All sub-areas").click();
      await expect(person(1)).toBeVisible();
      await expect(person(3)).toHaveCount(0);
      await find.getByRole("button", { name: "Clear filters" }).click();
      await expect(person(3)).toBeVisible();
      await expect(person(2)).toBeChecked();
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBeLessThanOrEqual(width + 1);
      expect(mutations).toEqual([]);
    });
  }
});
