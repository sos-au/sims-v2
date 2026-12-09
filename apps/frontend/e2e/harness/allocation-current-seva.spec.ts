import { expect, test } from "@playwright/test";
import type { TourAllocationWorkspace } from "../../src/lib/api-types";
import { mockAllocationRoster } from "./fixtures/mock-allocation-roster";

const ushering = "Ushering/Crowd Control";
const inside = "Inside Ushering";
const outside = "Outside Ushering";
const parentLabel = `${ushering} (Sunday)`;

function applicant(
  id: string,
  name: string,
  area: string,
  sub_area?: string,
): TourAllocationWorkspace["candidates"][number] {
  return {
    submission_id: id,
    display_name: name,
    sevadar_id: `sevadar-${id}`,
    identity_mode: "verified",
    external_reference_id: id,
    source_centre_id: "mel",
    source_centre_name: "Melbourne",
    availability: "yes",
    unavailable_dates: null,
    existing_seva: [{ category: "Satsang", area, sub_area, role: "SEVADAR" }],
  };
}

test("finds ordinary Sunday ushering by sub-area independently of saved tour allocations", async ({
  page,
  baseURL,
  isMobile,
}) => {
  if (!isMobile) await page.setViewportSize({ width: 1440, height: 900 });
  const maya = applicant("1", "Maya Example", ushering, inside);
  const ravi = applicant("2", "Ravi Example", ushering, outside);
  const priya = applicant("3", "Priya Example", "Kitchen");
  // Deliberately opposite: Maya serves inside on Sundays and outside on tour.
  const eventTarget = {
    id: "event-outside",
    label: `Master Tour / ${ushering} / ${outside}`,
    sub_area_name: outside,
    required_count: 4,
    assigned_count: 1,
  };
  const url = await mockAllocationRoster(page, baseURL!, {
    candidates: [maya, ravi, priya],
    targets: [eventTarget],
    assignments: [
      {
        id: "saved-1",
        submission_id: maya.submission_id,
        sevadar_id: maya.sevadar_id,
        display_name: maya.display_name,
        source_centre_name: maya.source_centre_name,
        target_id: eventTarget.id,
        target_label: eventTarget.label,
        sub_area_name: outside,
        role: "SEVADAR",
        notes: "",
        eligible: true,
        version: 1,
      },
    ],
  });
  const writes: string[] = [];
  page.on("request", (request) => {
    if (
      request.url().includes("/api/v1/") &&
      !["GET", "HEAD", "OPTIONS"].includes(request.method())
    ) {
      writes.push(`${request.method()} ${new URL(request.url()).pathname}`);
    }
  });
  await page.goto(url);
  const filters = page.getByRole("region", { name: "Find people" });
  const parent = filters.getByRole("combobox", {
    name: "Current seva",
    exact: true,
  });
  const refinements = filters.getByRole("group", {
    name: "Current seva sub-area",
    exact: true,
  });
  const leaf = (name: string) =>
    refinements.getByRole("button", { name, exact: true });
  const review = (name: string) =>
    page.getByRole("button", {
      name: `Review applicant: ${name}`,
      exact: true,
    });
  await expect(review(priya.display_name)).toBeVisible();
  if (isMobile) {
    await filters.getByRole("button", { name: "Filters", exact: true }).click();
  }
  await expect(parent).toBeVisible();
  await expect(refinements).toHaveCount(0);
  await expect(
    filters.getByRole("combobox", { name: "Current seva sub-area" }),
  ).toHaveCount(0);
  await parent.fill("Inside");
  const results = page.getByRole("listbox");
  await expect(results.getByRole("option")).toHaveText([parentLabel]);
  if (isMobile) {
    await results
      .getByRole("option", { name: parentLabel, exact: true })
      .click();
  } else {
    await parent.press("ArrowDown");
    await parent.press("Enter");
  }
  await expect(review(maya.display_name)).toBeVisible();
  await expect(review(ravi.display_name)).toBeVisible();
  await expect(review(priya.display_name)).toHaveCount(0);

  await expect(refinements.getByRole("button")).toHaveCount(3);
  for (const name of ["All sub-areas", inside, outside]) {
    await expect(leaf(name)).toBeVisible();
  }
  if (isMobile) {
    const buttons = await refinements.getByRole("button").evaluateAll((nodes) =>
      nodes.map((button) => {
        const { top, height } = button.getBoundingClientRect();
        return { top, height };
      }),
    );
    expect(
      buttons.every(
        ({ top, height }) => top === buttons[0].top && height >= 44,
      ),
    ).toBe(true);
  }
  await expect(leaf("All sub-areas")).toHaveAttribute("aria-pressed", "true");
  await leaf(inside).click();
  await expect(leaf(inside)).toHaveAttribute("aria-pressed", "true");
  await expect(review(maya.display_name)).toBeVisible();
  await expect(review(ravi.display_name)).toHaveCount(0);
  if (!isMobile) {
    const currentCell = page
      .getByRole("row")
      .filter({ has: review(maya.display_name) })
      .locator('[data-roster-column="current"]');
    await expect(
      currentCell.getByText(`${inside} (Sunday)`, { exact: true }),
    ).toBeVisible();
  }

  await review(maya.display_name).click();
  const sheet = page.getByRole("dialog", {
    name: maya.display_name,
    exact: true,
  });
  const section = (name: string) =>
    sheet
      .locator("section")
      .filter({ has: page.getByRole("heading", { name, exact: true }) });
  await expect(section("Current seva").getByRole("listitem")).toHaveText([
    `${inside} (Sunday)`,
  ]);
  await expect(section("Tour allocation").getByRole("listitem")).toContainText(
    outside,
  );
  await sheet.getByRole("button", { name: "Close", exact: true }).click();
  await leaf(outside).click();
  await expect(leaf(inside)).toHaveAttribute("aria-pressed", "false");
  await expect(leaf(outside)).toHaveAttribute("aria-pressed", "true");
  await expect(review(ravi.display_name)).toBeVisible();
  await expect(review(maya.display_name)).toHaveCount(0);
  await expect(review(priya.display_name)).toHaveCount(0);

  await leaf("All sub-areas").click();
  await expect(review(maya.display_name)).toBeVisible();
  await expect(review(ravi.display_name)).toBeVisible();
  await expect(review(priya.display_name)).toHaveCount(0);
  await leaf(outside).click();
  await filters.getByRole("button", { name: "Clear filters" }).click();
  for (const person of [maya, ravi, priya]) {
    await expect(review(person.display_name)).toBeVisible();
  }
  await expect(parent).toHaveValue("");
  await expect(refinements).toHaveCount(0);
  expect(writes).toEqual([]);
});
