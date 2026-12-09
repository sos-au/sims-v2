import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator } from "@playwright/test";
import { mockAllocationRoster } from "./fixtures/mock-allocation-roster";

function background(element: Locator) {
  return element.evaluate((el) => getComputedStyle(el).backgroundColor);
}

test("sign-in, settings and allocation dialogs share the same surfaces and action colour", async ({
  page,
  baseURL,
}) => {
  await page.goto("/sign-in");
  const signIn = page.getByRole("button", { name: "Sign in" });
  await expect(signIn).toBeVisible();
  const paper = await background(page.locator(".auth-page"));
  const surface = await background(page.locator(".auth-card"));
  const action = await background(signIn);
  expect(new Set([paper, surface, action]).size).toBe(3);
  const contrast = await new AxeBuilder({ page })
    .include(".auth-submit")
    .withRules(["color-contrast"])
    .analyze();
  expect(contrast.violations).toEqual([]);

  const rosterUrl = await mockAllocationRoster(page, baseURL!);
  await page.goto("/settings");
  await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();
  await expect(page.locator(".content")).toHaveCSS("background-color", paper);
  await expect(
    page.getByRole("navigation", { name: "Settings sections" }),
  ).toHaveCSS("background-color", surface);

  await page.goto(rosterUrl);
  await expect(page.getByRole("tab", { name: "Roster" })).toHaveCSS(
    "border-bottom-color",
    action,
  );
  const success = page.locator(".badge.ok").first();
  await expect(success).toHaveText("All dates");
  expect(await background(success)).not.toBe(action);
  await page
    .getByRole("button", { name: "Find match for Applicant 1", exact: true })
    .click();
  const dialog = page.getByRole("dialog", { name: "Find SIMS match" });
  await expect(dialog).toHaveCSS("background-color", surface);
});
