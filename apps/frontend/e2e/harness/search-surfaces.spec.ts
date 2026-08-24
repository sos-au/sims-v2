import { expect, test } from "@playwright/test";

const apiUrl = process.env.SIMS_E2E_API_URL ?? "http://localhost:18080";
const username = process.env.SIMS_E2E_USERNAME ?? "demo.admin";
const password =
  process.env.SIMS_E2E_PASSWORD ?? "local release passphrase 123";

const searchRoutes = [
  "/sangat",
  "/sevadars",
  "/allocation",
  "/attendance",
  "/attendance-intake",
  "/id-cards",
  "/id-cards/print",
  "/reports/allocation",
  "/reports/attendance",
  "/reports/certificates",
  "/reports/induction",
  "/reports/seva",
  "/visitors",
  "/waitlist",
] as const;
const filterRoutes = new Set([
  "/sangat",
  "/sevadars",
  "/reports/allocation",
  "/reports/attendance",
  "/reports/seva",
]);

test("search surfaces remain visible and bounded across list pages", async ({
  page,
}, testInfo) => {
  const login = await page.request.post(`${apiUrl}/api/v1/auth/login`, {
    data: { username, password },
  });
  expect(login.ok()).toBe(true);
  const loginBody = (await login.json()) as { csrf_token: string };
  await page.addInitScript((csrfToken) => {
    window.sessionStorage.setItem("sims.csrfToken", csrfToken);
  }, loginBody.csrf_token);
  if (testInfo.project.name === "chromium-desktop") {
    await page.setViewportSize({ width: 1440, height: 900 });
  }
  let referenceFilterLabelStyle: {
    fontSize: string;
    fontWeight: string;
    letterSpacing: string;
    textTransform: string;
  } | null = null;

  for (const route of searchRoutes) {
    await page.goto(route);
    const searchbar = page.locator(".content .searchbar:visible").first();
    await expect(searchbar).toBeVisible();
    await expect(searchbar.locator("input")).toBeVisible();
    expect(
      await page.evaluate(() => {
        const content = document.querySelector<HTMLElement>(".content");
        const toolbar = document.querySelector<HTMLElement>(".list-toolbar");
        const toolbarRect = toolbar?.getBoundingClientRect();
        return (
          document.documentElement.scrollWidth <= window.innerWidth + 1 &&
          (!content || content.scrollWidth <= content.clientWidth + 1) &&
          (!toolbarRect || toolbarRect.right <= window.innerWidth + 1)
        );
      }),
    ).toBe(true);

    if (filterRoutes.has(route)) {
      const captureScreenshots = route === "/sangat" || route === "/sevadars";
      await page.screenshot({
        path: testInfo.outputPath(`${route.slice(1)}-search-surface.png`),
        fullPage: true,
      });
      const filterButton = route.startsWith("/reports/")
        ? page.getByRole("button", { name: "More filters", exact: true })
        : page.getByRole("button", { name: /^Filters/ });
      await filterButton.click();
      const labelSelector =
        route === "/sangat"
          ? ".filter-control > span"
          : ".filter-panel-grid label > span";
      const labels = page.locator(labelSelector);
      await expect(labels.first()).toBeVisible();
      const labelStyles = await labels.evaluateAll((elements) =>
        elements.map((element) => {
          const style = window.getComputedStyle(element);
          return {
            fontSize: style.fontSize,
            fontWeight: style.fontWeight,
            letterSpacing: style.letterSpacing,
            textTransform: style.textTransform,
          };
        }),
      );
      expect(labelStyles.length).toBeGreaterThan(0);
      for (const labelStyle of labelStyles) {
        expect(labelStyle.fontSize).toBe("12.5px");
        expect(labelStyle.fontWeight).toBe("600");
        expect(labelStyle.textTransform).toBe("uppercase");
        if (referenceFilterLabelStyle) {
          expect(labelStyle).toEqual(referenceFilterLabelStyle);
        } else {
          referenceFilterLabelStyle = labelStyle;
        }
      }
      if (captureScreenshots) {
        await page.screenshot({
          path: testInfo.outputPath(`${route.slice(1)}-filter-surface.png`),
          fullPage: true,
        });
      }
    }
  }
});
