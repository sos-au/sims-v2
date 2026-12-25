import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const apiUrl = process.env.SIMS_E2E_API_URL ?? "http://localhost:18080";
const username = process.env.SIMS_E2E_USERNAME ?? "demo.admin";
const password =
  process.env.SIMS_E2E_PASSWORD ?? "local release passphrase 123";

const TABLE_HEADERS = [
  "Slot",
  "Check-ins",
  "Check-outs",
  "Currently on site",
  "Checked in so far",
];

test("today's count opens without sign-in and shows the figures only", async ({
  page,
}) => {
  await page.goto("/todays_count");

  await expect(page.getByRole("group", { name: "On site now" })).toBeVisible();
  await expect(
    page.getByRole("group", { name: "Checked in today" }),
  ).toBeVisible();
  await expect(page.getByText(/^Updated \d{2}:\d{2} (am|pm)$/)).toBeVisible();
  await expect(page).toHaveURL(/\/todays_count$/);
  await expect(page.getByRole("link", { name: "Back to SIMS" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "1 hour" })).toHaveCount(0);

  const accessibility = await new AxeBuilder({ page })
    .include("main")
    .analyze();
  expect(
    accessibility.violations.filter((violation) =>
      ["serious", "critical"].includes(violation.impact ?? ""),
    ),
  ).toEqual([]);
});

test("a signed-in admin sees the breakdown table", async ({ page }) => {
  const login = await page.request.post(`${apiUrl}/api/v1/auth/login`, {
    data: { username, password },
  });
  expect(login.ok()).toBe(true);
  const { csrf_token: csrfToken } = (await login.json()) as {
    csrf_token: string;
  };
  await page.addInitScript((token) => {
    window.sessionStorage.setItem("sims.csrfToken", token);
  }, csrfToken);

  // One check-in today gives the breakdown a slot. A sevadar who is already
  // checked in (409) is just as good.
  const list = await page.request.get(`${apiUrl}/api/v1/sevadars?limit=1`);
  expect(list.ok()).toBe(true);
  const { items } = (await list.json()) as { items: { id: string }[] };
  expect(items.length).toBeGreaterThan(0);
  const checkIn = await page.request.post(
    `${apiUrl}/api/v1/sevadars/${items[0].id}/attendance`,
    { data: {}, headers: { "x-csrf-token": csrfToken } },
  );
  expect([201, 409]).toContain(checkIn.status());

  const countPaths: string[] = [];
  page.on("request", (request) => {
    const { pathname } = new URL(request.url());
    if (pathname.startsWith("/api/v1/todays-count")) countPaths.push(pathname);
  });
  await page.goto("/todays_count");

  await expect(page.getByRole("link", { name: "Back to SIMS" })).toBeVisible();
  await expect(page.getByRole("button", { name: "30 min" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  const table = page.getByRole("table");
  await expect(table).toBeVisible();
  await expect(table.getByRole("columnheader")).toHaveText(TABLE_HEADERS);
  await expect(table.getByText("so far", { exact: true })).toBeVisible();
  // The breakdown reply carries the figures, so the admin needs no other count.
  expect(countPaths.length).toBeGreaterThan(0);
  expect(new Set(countPaths)).toEqual(
    new Set(["/api/v1/todays-count/breakdown"]),
  );
});
