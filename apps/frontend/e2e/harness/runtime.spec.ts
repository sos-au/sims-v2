import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const apiUrl = process.env.SIMS_E2E_API_URL ?? "http://localhost:18080";
const username = process.env.SIMS_E2E_USERNAME ?? "demo.admin";
const password =
  process.env.SIMS_E2E_PASSWORD ?? "local release passphrase 123";

interface CentreResponse {
  name: string;
}

interface CurrentUserResponse {
  username: string;
}

interface FamilyMemberResponse {
  id: string;
  first_name: string | null;
  last_name: string | null;
}

interface FamilyResponse {
  id: string;
  human_ref: string | null;
  suburb: string | null;
  sangats: FamilyMemberResponse[];
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

const harness = test.extend<{ runtimeErrors: string[] }>({
  runtimeErrors: [
    async ({ page }, use, testInfo) => {
      const runtimeErrors: string[] = [];
      await page.route(
        /^https:\/\/fonts\.(googleapis|gstatic)\.com\//,
        (route) =>
          route.fulfill({ body: "", contentType: "text/css", status: 200 }),
      );
      page.on("console", (message) => {
        if (message.type() === "error") runtimeErrors.push(message.text());
      });
      page.on("pageerror", (error) => runtimeErrors.push(error.message));
      page.on("requestfailed", (request) => {
        const errorText = request.failure()?.errorText;
        // Next.js prefetches the RSC payload behind every link in view and
        // cancels it when the link unmounts, which the browser reports as an
        // aborted request. Match that exact shape only, so a genuine network
        // fault on a prefetch URL still fails the run.
        if (
          errorText === "net::ERR_ABORTED" &&
          request.url().includes("_rsc=")
        ) {
          return;
        }
        runtimeErrors.push(`${request.method()} ${request.url()} ${errorText}`);
      });
      await use(runtimeErrors);
      if (runtimeErrors.length > 0) {
        await testInfo.attach("runtime-errors", {
          body: runtimeErrors.join("\n"),
          contentType: "text/plain",
        });
      }
      expect(runtimeErrors).toEqual([]);
    },
    { auto: true },
  ],
});

harness.describe("generic browser runtime harness", () => {
  harness(
    "Sevadars links its directory and assignments views and preserves old bookmarks",
    async ({ page }) => {
      const login = await page.request.post(`${apiUrl}/api/v1/auth/login`, {
        data: { username, password },
      });
      expect(login.ok()).toBe(true);
      const writes: string[] = [];
      page.on("request", (request) => {
        const { pathname } = new URL(request.url());
        if (
          pathname.startsWith("/api/v1/") &&
          ["POST", "PUT", "PATCH", "DELETE"].includes(request.method())
        ) {
          writes.push(`${request.method()} ${pathname}`);
        }
      });
      const views = page.getByRole("navigation", { name: "Sevadars views" });
      const directory = views.getByRole("link", {
        name: "Sevadars",
        exact: true,
      });
      const assignments = views.getByRole("link", {
        name: "Seva assignments",
        exact: true,
      });

      await page.goto("/sevadars");
      await expect(
        page.getByRole("heading", { name: "Sevadars", exact: true }),
      ).toBeVisible();
      await expect(directory).toHaveAttribute("aria-current", "page");
      await expect(assignments).not.toHaveAttribute("aria-current", "page");

      await assignments.click();
      await expect(page).toHaveURL(/\/sevadars\/assignments$/);
      await expect(assignments).toHaveAttribute("aria-current", "page");
      await expect(directory).not.toHaveAttribute("aria-current", "page");
      await expect(
        page.getByRole("button", { name: "Assign seva", exact: true }),
      ).toBeVisible();

      await directory.click();
      await expect(page).toHaveURL(/\/sevadars$/);
      await expect(directory).toHaveAttribute("aria-current", "page");

      await page.goto("/seva");
      await expect(page).toHaveURL(/\/sevadars\/assignments$/);
      await expect(assignments).toHaveAttribute("aria-current", "page");
      expect(writes).toEqual([]);
    },
  );

  harness("backend health responds", async ({ request }) => {
    const response = await request.get(`${apiUrl}/health`);
    expect(response.ok()).toBe(true);
    const body = await response.json();
    expect(body).toEqual({
      status: "ok",
      service: "sims-backend",
    });
  });

  harness(
    "public sign-in page loads with accessible form",
    async ({ page }) => {
      await page.goto("/sign-in");

      await expect(page.getByRole("heading", { name: "SIMS" })).toBeVisible();
      await expect(page.getByLabel("Username")).toBeVisible();
      const password = page.getByLabel("Password");
      await expect(password).toBeVisible();
      await expect(password).toHaveAttribute("type", "password");
      await expect(page.getByRole("button", { name: "Sign in" })).toBeEnabled();
      await page.keyboard.press("Tab");
      await expect(page.getByLabel("Username")).toBeFocused();
      await page.getByRole("button", { name: "Show secret" }).click();
      await expect(password).toHaveAttribute("type", "text");
      await page.getByRole("button", { name: "Hide secret" }).click();
      await expect(password).toHaveAttribute("type", "password");

      const accessibility = await new AxeBuilder({ page })
        .include("form")
        .analyze();
      expect(accessibility.violations).toEqual([]);
    },
  );

  harness(
    "seeded runtime serves primary shell and Sangat data",
    async ({ page }) => {
      const login = await page.request.post(`${apiUrl}/api/v1/auth/login`, {
        data: { username, password },
      });
      expect(login.ok()).toBe(true);
      const loginBody = (await login.json()) as { csrf_token: string };
      await page.addInitScript((csrfToken) => {
        window.sessionStorage.setItem("sims.csrfToken", csrfToken);
      }, loginBody.csrf_token);

      const currentUserResponse = page.waitForResponse(
        (response) =>
          response.url() === `${apiUrl}/api/v1/users/me` &&
          response.status() === 200,
      );
      const centresResponse = page.waitForResponse(
        (response) =>
          response.url() === `${apiUrl}/api/v1/centres` &&
          response.status() === 200,
      );

      await page.goto("/");
      const currentUserApiResponse = await currentUserResponse;
      const centresApiResponse = await centresResponse;
      const currentUser =
        (await currentUserApiResponse.json()) as CurrentUserResponse;
      const centres = (await centresApiResponse.json()) as CentreResponse[];
      expect(currentUser.username).toBe(username);
      expect(centres.length).toBeGreaterThan(0);
      await expect(page).toHaveURL(/\/sangat$/);
      const centreNameMatcher = new RegExp(
        centres.map((centre) => escapeRegExp(centre.name)).join("|"),
        "i",
      );

      await expect(page.getByRole("heading", { name: "Sangat" })).toBeVisible();
      await expect(
        page.getByRole("button", {
          name: centreNameMatcher,
        }),
      ).toBeVisible();
      const centreSwitcher = page.getByRole("button", {
        name: centreNameMatcher,
      });
      await centreSwitcher.click();
      const switchCentreLabel = page.getByText("Switch centre", {
        exact: true,
      });
      await expect(switchCentreLabel).toBeVisible();
      await page
        .locator(".MuiMenu-root .MuiBackdrop-root")
        .click({ position: { x: 4, y: 4 } });
      await expect(switchCentreLabel).toBeHidden();
      await expect(
        page.getByRole("link", { name: "Add Sangat Person" }),
      ).toBeVisible();
      await expect(
        page.locator(".sidebar").getByRole("link", {
          name: "Waitlist",
          exact: true,
        }),
      ).toHaveCount(1);

      const mfaStatusResponse = page.waitForResponse(
        (response) =>
          response.url() === `${apiUrl}/api/v1/auth/mfa/status` &&
          response.request().method() === "GET",
      );
      await page.goto("/settings/security");
      expect((await mfaStatusResponse).status()).toBe(200);
      await expect(
        page.getByRole("heading", { name: "Security", exact: true }),
      ).toBeVisible();
      await expect(page.locator(".settings-detail-card")).toBeVisible();
      await expect(
        page.getByRole("button", { name: "Set up authenticator" }),
      ).toBeVisible();
      const securityAccessibility = await new AxeBuilder({ page })
        .include(".content")
        .analyze();
      expect(securityAccessibility.violations).toEqual([]);

      await page.goto("/settings");
      await page.getByRole("link", { name: /Tour EOI feed/ }).click();
      await expect(
        page.getByRole("heading", { name: "Tour EOI feed" }),
      ).toBeVisible();
      await expect(page.getByLabel("Feed URL")).toBeVisible();
      await expect(page.getByLabel(/API key/i).first()).toHaveAttribute(
        "type",
        "password",
      );
      await expect(
        page.getByRole("button", { name: "Save feed settings" }),
      ).toBeEnabled();

      await page.goto("/settings/check-in");
      await expect(
        page.getByRole("heading", { name: "Check-in Policy", exact: true }),
      ).toBeVisible();
      await expect(page.locator(".settings-detail-card")).toBeVisible();
      await expect(
        page.getByRole("heading", { name: "Required gates", exact: true }),
      ).toBeVisible();
      await expect(page.getByRole("checkbox").first()).toBeVisible();

      const accessibility = await new AxeBuilder({ page })
        .include(".content")
        .analyze();
      expect(accessibility.violations).toEqual([]);
    },
  );

  harness(
    "attendance import workspace loads with centre-scoped review controls",
    async ({ page }) => {
      const login = await page.request.post(`${apiUrl}/api/v1/auth/login`, {
        data: { username, password },
      });
      expect(login.ok()).toBe(true);
      const loginBody = (await login.json()) as { csrf_token: string };
      await page.addInitScript((csrfToken) => {
        window.sessionStorage.setItem("sims.csrfToken", csrfToken);
      }, loginBody.csrf_token);

      await page.goto("/attendance-intake");
      await expect(
        page.getByRole("heading", { name: "Attendance Import" }),
      ).toBeVisible();
      await expect(
        page.getByRole("button", { name: "Upload file", exact: true }),
      ).toBeVisible();
      await expect(page.getByText(/^Check-ins:/).first()).toBeVisible();
      for (const name of [
        "Attendance Import",
        "Sevadar Attendance",
        "Temporary cards",
      ]) {
        await expect(
          page.locator(".sidebar").getByRole("link", { name, exact: true }),
        ).toBeVisible();
      }
      await expect(
        page.getByRole("button", { name: "Sign out", exact: true }),
      ).toBeVisible();
      await page
        .getByRole("button", { name: "List view", exact: true })
        .click();
      await expect(page.getByLabel("Search by name or mobile")).toBeVisible();
      // The people-table filters are native selects, so the browser draws
      // their menus and there is no custom menu position to check.
      await expect(
        page.getByRole("combobox", { name: "Status", exact: true }),
      ).toBeVisible();

      const accessibility = await new AxeBuilder({ page })
        .include(".content")
        .analyze();
      expect(accessibility.violations).toEqual([]);
    },
  );

  harness("household search reports no matches", async ({ page }) => {
    const login = await page.request.post(`${apiUrl}/api/v1/auth/login`, {
      data: { username, password },
    });
    expect(login.ok()).toBe(true);
    const loginBody = (await login.json()) as { csrf_token: string };
    await page.addInitScript((csrfToken) => {
      window.sessionStorage.setItem("sims.csrfToken", csrfToken);
    }, loginBody.csrf_token);

    await page.goto("/sangat");
    await expect(page.getByRole("heading", { name: "Sangat" })).toBeVisible();
    await page.getByRole("button", { name: "Households" }).click();
    await page
      .getByPlaceholder("Search name, phone, suburb or FAM ID…")
      .fill("NoSuchHouseholdMatch");
    await expect(
      page.getByText("No households match your search."),
    ).toBeVisible();
  });

  harness("household search shows loading state", async ({ page }) => {
    const login = await page.request.post(`${apiUrl}/api/v1/auth/login`, {
      data: { username, password },
    });
    expect(login.ok()).toBe(true);
    const loginBody = (await login.json()) as { csrf_token: string };
    await page.addInitScript((csrfToken) => {
      window.sessionStorage.setItem("sims.csrfToken", csrfToken);
    }, loginBody.csrf_token);

    await page.goto("/sangat");
    await expect(page.getByRole("heading", { name: "Sangat" })).toBeVisible();
    await page.getByRole("button", { name: "Households" }).click();
    await page.route("**/api/v1/families**", async (route) => {
      const url = new URL(route.request().url());
      if (url.searchParams.has("search")) {
        await new Promise((resolve) => setTimeout(resolve, 750));
      }
      await route.continue();
    });
    await page
      .getByPlaceholder("Search name, phone, suburb or FAM ID…")
      .fill("LoadingHousehold");
    await expect(page.getByText("Loading households…")).toBeVisible();
  });

  harness("household search reports lookup failure", async ({ page }) => {
    const login = await page.request.post(`${apiUrl}/api/v1/auth/login`, {
      data: { username, password },
    });
    expect(login.ok()).toBe(true);
    const loginBody = (await login.json()) as { csrf_token: string };
    await page.addInitScript((csrfToken) => {
      window.sessionStorage.setItem("sims.csrfToken", csrfToken);
    }, loginBody.csrf_token);

    await page.goto("/sangat");
    await expect(page.getByRole("heading", { name: "Sangat" })).toBeVisible();
    await page.getByRole("button", { name: "Households" }).click();
    await page.route("**/api/v1/families**", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: "not-json",
      }),
    );
    const failedResponse = page.waitForResponse(
      (response) =>
        response.url().includes("/api/v1/families") &&
        response.url().includes("search=LookupFailure"),
    );
    await page
      .getByPlaceholder("Search name, phone, suburb or FAM ID…")
      .fill("LookupFailure");
    expect(await (await failedResponse).text()).toBe("not-json");
    await expect(page.getByText("Could not load households.")).toBeVisible();
  });

  harness(
    "new sangat form searches families by member name",
    async ({ page }) => {
      const login = await page.request.post(`${apiUrl}/api/v1/auth/login`, {
        data: { username, password },
      });
      expect(login.ok()).toBe(true);
      const loginBody = (await login.json()) as { csrf_token: string };
      await page.addInitScript((csrfToken) => {
        window.sessionStorage.setItem("sims.csrfToken", csrfToken);
      }, loginBody.csrf_token);

      const initialFamiliesResponse = page.waitForResponse((response) => {
        const url = new URL(response.url());
        return (
          url.pathname.endsWith("/api/v1/families") &&
          !url.searchParams.has("search")
        );
      });
      await page.goto("/sangat/new");
      await expect(
        page.getByRole("heading", { name: "Add sangat person" }),
      ).toBeVisible();

      const initialResponse = await initialFamiliesResponse;
      const initialFamilies =
        (await initialResponse.json()) as FamilyResponse[];
      const family = initialFamilies.find(
        (item) => item.sangats.length > 0 && item.human_ref,
      );
      if (!family?.human_ref)
        throw new Error("Seeded runtime has no referenced family member");
      const familyRef = family.human_ref;
      const member = family.sangats[0];
      const searchTerm = member.last_name || member.first_name;
      if (!searchTerm) throw new Error("Seeded family member has no name");
      const searchTermLower = searchTerm.toLowerCase();

      const familySearch = page.getByLabel("Find existing family");
      await expect(familySearch).toHaveAttribute("maxlength", "100");
      const familyResponse = page.waitForResponse((response) => {
        const url = new URL(response.url());
        return (
          url.pathname.endsWith("/api/v1/families") &&
          url.searchParams.get("search") === searchTerm
        );
      });
      await familySearch.fill(searchTerm);
      const response = await familyResponse;
      expect(response.ok()).toBe(true);
      const results = (await response.json()) as FamilyResponse[];
      expect(results.some((item) => item.id === family.id)).toBe(true);
      expect(
        results.every(
          (item) =>
            item.suburb?.toLowerCase().includes(searchTermLower) ||
            item.sangats.some((itemMember) =>
              [itemMember.first_name, itemMember.last_name].some((name) =>
                name?.toLowerCase().includes(searchTermLower),
              ),
            ),
        ),
      ).toBe(true);
      await page.getByRole("option").filter({ hasText: familyRef }).click();
      await expect(familySearch).toHaveValue(
        new RegExp(escapeRegExp(familyRef)),
      );
      await expect(
        page.getByText("Suburb comes from the selected family."),
      ).toBeVisible();

      await page.route("**/api/v1/sangat", async (route) => {
        if (route.request().method() !== "POST") {
          await route.continue();
          return;
        }
        await route.fulfill({
          status: 201,
          contentType: "application/json",
          body: JSON.stringify({ id: "test-sangat" }),
        });
      });
      const createRequest = page.waitForRequest(
        (request) =>
          request.url().endsWith("/api/v1/sangat") &&
          request.method() === "POST",
      );
      await page.getByLabel("First name").fill("New");
      await page.getByLabel("Family name").fill("Person");
      await page.getByLabel(/^Title/).selectOption("MS");
      await page.getByLabel("Gender").selectOption("FEMALE");
      await page.getByRole("button", { name: "Create Sangat Person" }).click();
      const payload = (await createRequest).postDataJSON() as {
        family_id?: string;
      };
      expect(payload.family_id).toBe(family.id);
    },
  );

  harness(
    "new family save is available when family lookup fails",
    async ({ page }) => {
      const login = await page.request.post(`${apiUrl}/api/v1/auth/login`, {
        data: { username, password },
      });
      expect(login.ok()).toBe(true);
      const loginBody = (await login.json()) as { csrf_token: string };
      await page.addInitScript((csrfToken) => {
        window.sessionStorage.setItem("sims.csrfToken", csrfToken);
      }, loginBody.csrf_token);
      await page.route("**/api/v1/families**", (route) =>
        route.fulfill({
          status: 200,
          contentType: "application/json",
          body: "not-json",
        }),
      );

      await page.goto("/sangat/new");
      await expect(
        page.getByRole("heading", { name: "Add sangat person" }),
      ).toBeVisible();
      await page.getByLabel("Find existing family").click();
      await expect(page.getByText("Could not load families.")).toBeVisible();
      await expect(page.getByRole("button", { name: "Retry" })).toBeVisible();
      await page.getByLabel("First name").fill("Lookup");
      await page.getByLabel("Family name").fill("Person");
      await page.getByLabel(/^Title/).selectOption("MS");
      await page.getByLabel("Gender").selectOption("FEMALE");
      // The suburb picker is a state-scoped dropdown fed by the seeded
      // catalogue, so take whichever option the active centre's state offers
      // rather than naming one.
      const suburb = page.getByLabel("Suburb for new one-person household");
      await expect(suburb).toBeEnabled();
      const firstSuburb = await suburb
        .locator('option:not([value=""])')
        .first()
        .getAttribute("value");
      expect(firstSuburb).toBeTruthy();
      await suburb.selectOption(firstSuburb as string);
      await expect(
        page.getByRole("button", { name: "Create Sangat Person" }),
      ).toBeEnabled();
    },
  );

  harness(
    "Field Sheet list headers fit desktop and stay usable on mobile",
    async ({ page }, testInfo) => {
      const login = await page.request.post(`${apiUrl}/api/v1/auth/login`, {
        data: { username, password },
      });
      expect(login.ok()).toBe(true);
      const loginBody = (await login.json()) as { csrf_token: string };
      await page.addInitScript((csrfToken) => {
        window.sessionStorage.setItem("sims.csrfToken", csrfToken);
      }, loginBody.csrf_token);

      const assertHeaderCopyFits = async (
        selector: string,
        actionName?: string,
      ) => {
        const headerCopy = page.locator(selector);
        await expect(headerCopy).toBeVisible();
        if (actionName) {
          const pageHead = page.locator(".field-sheet-list .page-head");
          await expect(
            pageHead.getByRole("button", { name: actionName, exact: true }).or(
              pageHead.getByRole("link", {
                name: actionName,
                exact: true,
              }),
            ),
          ).toBeVisible();
        }
        expect(
          await page.evaluate((copySelector) => {
            const content = document.querySelector<HTMLElement>(".content");
            const copy = document.querySelector<HTMLElement>(copySelector);
            const header = copy?.closest<HTMLElement>(".page-head");
            const copyRect = copy?.getBoundingClientRect();
            const actionRects = header
              ? Array.from(header.children)
                  .slice(1)
                  .map((child) => child.getBoundingClientRect())
              : [];
            const actionsAvoidCopy = actionRects.every(
              (actionRect) =>
                !copyRect ||
                actionRect.right <= copyRect.left ||
                actionRect.left >= copyRect.right ||
                actionRect.bottom <= copyRect.top ||
                actionRect.top >= copyRect.bottom,
            );
            return (
              document.documentElement.scrollWidth <= window.innerWidth + 1 &&
              (!content || content.scrollWidth <= content.clientWidth + 1) &&
              actionsAvoidCopy
            );
          }, selector),
        ).toBe(true);

        if (testInfo.project.name === "chromium-desktop") {
          const metrics = await headerCopy.evaluate((element) => {
            const lineHeight = Number.parseFloat(
              window.getComputedStyle(element).lineHeight,
            );
            return {
              height: element.getBoundingClientRect().height,
              lineHeight,
            };
          });
          expect(metrics.height).toBeLessThanOrEqual(metrics.lineHeight + 1);
        }
      };

      const headerRoutes = [
        ["/sangat", "Sangat", "Download CSV"],
        ["/waitlist", "Seva waitlist", "Download CSV"],
        ["/visitors", "Interstate Sevadars", "Import handoff"],
        ["/allocation", "Allocation", "Add allocation demand"],
        ["/rotation", "Rotation planner", "New rotation"],
        ["/sevadars", "Sevadars", "Add sevadar"],
      ] as const;

      for (const [route, heading, actionName] of headerRoutes) {
        await page.goto(route);
        await expect(
          page.getByRole("heading", { name: heading }),
        ).toBeVisible();
        await expect(page.locator(".field-sheet-list")).toBeVisible();
        await assertHeaderCopyFits(
          ".field-sheet-list .page-head .subtitle",
          actionName,
        );
      }

      await page.goto("/rotation");
      await expect(
        page.getByRole("heading", { name: "Rotation planner" }),
      ).toBeVisible();
      await expect(page.getByTitle("Rotation in progress")).toHaveCount(0);
      await page.screenshot({
        path: testInfo.outputPath("rotation-field-sheet.png"),
        fullPage: true,
      });

      await page.goto("/settings");
      await expect(
        page.getByRole("heading", { name: "Settings" }),
      ).toBeVisible();
      await expect(page.locator(".section-register")).toBeVisible();
      await expect(page.locator(".section-register-row").first()).toBeVisible();
      await assertHeaderCopyFits(".field-sheet-list .page-head .faint");
      await page.screenshot({
        path: testInfo.outputPath("settings-field-sheet.png"),
        fullPage: true,
      });
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth + 1,
        ),
      ).toBe(true);

      await page.goto("/reports");
      await expect(
        page.getByRole("heading", { name: "Reports", exact: true }),
      ).toBeVisible();
      await expect(page.locator(".section-register")).toBeVisible();
      await expect(page.locator(".section-register-row").first()).toBeVisible();
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth + 1,
        ),
      ).toBe(true);
    },
  );

  harness(
    "selected Sangat and Sevadar actions stay bounded and clearable",
    async ({ page }) => {
      const login = await page.request.post(`${apiUrl}/api/v1/auth/login`, {
        data: { username, password },
      });
      expect(login.ok()).toBe(true);
      const loginBody = (await login.json()) as { csrf_token: string };
      await page.addInitScript((csrfToken) => {
        window.sessionStorage.setItem("sims.csrfToken", csrfToken);
      }, loginBody.csrf_token);

      await page.goto("/sangat");
      await expect(page.getByRole("heading", { name: "Sangat" })).toBeVisible();
      const sangatSelectAll = page.getByRole("checkbox", {
        name: "Select all Sangat on page",
      });
      await expect(sangatSelectAll).toBeVisible();
      await sangatSelectAll.check();
      await expect(
        page.getByRole("region", { name: "Selected record actions" }),
      ).toBeVisible();
      await expect(
        page.getByRole("button", { name: "Export selected CSV" }),
      ).toBeVisible();
      await page.getByRole("button", { name: "Clear selection" }).click();
      await expect(
        page.getByRole("region", { name: "Selected record actions" }),
      ).toHaveCount(0);

      await page.goto("/sevadars");
      await expect(
        page.getByRole("heading", { name: "Sevadars" }),
      ).toBeVisible();
      await page
        .getByRole("checkbox", { name: "Select all Sevadars on page" })
        .check();
      await expect(
        page.getByRole("button", { name: "Profile archive" }),
      ).toBeVisible();
      await expect(
        page.getByRole("region", { name: "Selected record actions" }),
      ).toBeVisible();
      await expect(
        page.getByRole("button", { name: "Export selected CSV" }),
      ).toBeVisible();
      await page.getByRole("button", { name: "Clear selection" }).click();
      await expect(
        page.getByRole("region", { name: "Selected record actions" }),
      ).toHaveCount(0);
    },
  );
});
