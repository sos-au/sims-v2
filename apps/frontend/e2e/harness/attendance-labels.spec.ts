import {
  expect,
  test,
  type APIRequestContext,
  type Page,
} from "@playwright/test";

const apiUrl = process.env.SIMS_E2E_API_URL ?? "http://localhost:18080";
const username = process.env.SIMS_E2E_USERNAME ?? "demo.admin";
const password =
  process.env.SIMS_E2E_PASSWORD ?? "local release passphrase 123";

type Saved = { id: string; back_dated: boolean; modified: boolean };
type Sevadar = { id: string; centre_id: string };
type Entry = { sevadar: Sevadar; start: string; end: string; reason: string };

async function signIn(page: Page): Promise<string> {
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
  return csrfToken;
}

// 14:00 to 15:00 is the same calendar day in UTC and in every Australian zone.
function daysAgo(days: number): string {
  const day = new Date(Date.now() - days * 24 * 60 * 60 * 1000);
  return day.toISOString().slice(0, 10);
}

// The entry is saved at the sevadar's own centre. Every harness centre keeps
// the default Melbourne zone, so near Melbourne midnight the entry for today,
// which starts 2 minutes back, can fall on a day other than the day it is
// saved.
function minutesIntoCentreDay(): number {
  const parts = new Intl.DateTimeFormat("en-AU", {
    timeZone: "Australia/Melbourne",
    hour: "numeric",
    minute: "numeric",
    hourCycle: "h23",
  }).formatToParts(new Date());
  const part = (type: string) =>
    Number(parts.find((item) => item.type === type)?.value);
  return part("hour") * 60 + part("minute");
}

function minutesAgo(minutes: number): string {
  return new Date(Date.now() - minutes * 60 * 1000).toISOString();
}

function onDay(sevadar: Sevadar, day: string, reason: string): Entry {
  return { sevadar, start: `${day}T14:00:00`, end: `${day}T15:00:00`, reason };
}

async function record(
  request: APIRequestContext,
  csrfToken: string,
  { sevadar, start, end, reason }: Entry,
): Promise<Saved> {
  const response = await request.post(
    `${apiUrl}/api/v1/sevadars/${sevadar.id}/attendance`,
    {
      data: {
        centre_id: sevadar.centre_id,
        start_time: start,
        end_time: end,
        manual_reason: reason,
      },
      headers: { "x-csrf-token": csrfToken },
    },
  );
  expect(response.status(), await response.text()).toBe(201);
  return (await response.json()) as Saved;
}

async function sevadarForLabels(request: APIRequestContext): Promise<Sevadar> {
  // The today's count test checks in the first sevadar of the plain list.
  const first = await request.get(`${apiUrl}/api/v1/sevadars?limit=1`);
  expect(first.ok()).toBe(true);
  const [taken] = ((await first.json()) as { items: Sevadar[] }).items;
  const active = await request.get(
    `${apiUrl}/api/v1/sevadars?status=Active&limit=2`,
  );
  expect(active.ok()).toBe(true);
  const { items } = (await active.json()) as { items: Sevadar[] };
  const sevadar = items.find((item) => item.id !== taken?.id);
  expect(sevadar, "an active sevadar for the label test").toBeDefined();
  return sevadar as Sevadar;
}

test("profile attendance rows show Back-dated and Modified", async ({
  page,
}, testInfo) => {
  const minutes = minutesIntoCentreDay();
  test.skip(
    minutes < 5 || minutes >= 24 * 60 - 5,
    "The entry for today needs 5 minutes clear of the centre's midnight",
  );
  const csrfToken = await signIn(page);
  const sevadar = await sevadarForLabels(page.request);
  // Both browser projects use the same sevadar; the run tag keeps each
  // project's comments unique, also when a harness database is reused.
  const tag = `${testInfo.project.name} ${Date.now()}`;
  const changedDay = daysAgo(9);

  const today = await record(page.request, csrfToken, {
    sevadar,
    start: minutesAgo(2),
    end: minutesAgo(1),
    reason: `Harness entry for today ${tag}`,
  });
  const late = await record(
    page.request,
    csrfToken,
    onDay(sevadar, daysAgo(5), `Harness entry five days late ${tag}`),
  );
  const changed = await record(
    page.request,
    csrfToken,
    onDay(sevadar, changedDay, `Harness entry nine days late ${tag}`),
  );
  expect([today.back_dated, late.back_dated, changed.back_dated]).toEqual([
    false,
    true,
    true,
  ]);
  const correction = await page.request.post(
    `${apiUrl}/api/v1/sevadars/${sevadar.id}/attendance/${changed.id}/correct`,
    {
      data: {
        reason: `Harness check-out time fixed ${tag}`,
        end_time: `${changedDay}T16:00:00`,
      },
      headers: { "x-csrf-token": csrfToken },
    },
  );
  expect(correction.status(), await correction.text()).toBe(200);
  const corrected = (await correction.json()) as Saved;
  expect([corrected.back_dated, corrected.modified]).toEqual([true, true]);

  await page.goto(`/sevadars/${sevadar.id}`);
  await page.getByRole("tab", { name: "Attendance" }).click();

  const todayRow = page
    .locator(".sevadar-attendance-record-heading")
    .filter({ hasText: `Comment: Harness entry for today ${tag}` });
  const lateRow = page
    .locator(".sevadar-attendance-record-heading")
    .filter({ hasText: `Comment: Harness entry five days late ${tag}` });
  const changedRow = page
    .locator(".sevadar-attendance-record-heading")
    .filter({ hasText: `Comment: Harness check-out time fixed ${tag}` });
  await expect(todayRow).toHaveCount(1);
  await expect(lateRow).toHaveCount(1);
  await expect(changedRow).toHaveCount(1);
  await expect(todayRow.getByText("Back-dated", { exact: true })).toHaveCount(
    0,
  );
  await expect(todayRow.getByText("Modified", { exact: true })).toHaveCount(0);
  await expect(lateRow.getByText("Back-dated", { exact: true })).toBeVisible();
  await expect(lateRow.getByText("Modified", { exact: true })).toHaveCount(0);
  await expect(
    changedRow.getByText("Back-dated", { exact: true }),
  ).toBeVisible();
  await expect(changedRow.getByText("Modified", { exact: true })).toBeVisible();
});
