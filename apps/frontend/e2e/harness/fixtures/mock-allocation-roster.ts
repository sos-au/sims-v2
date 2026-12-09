import type { Page } from "@playwright/test";
import type { TourAllocationWorkspace } from "../../../src/lib/api-types";

/** Serve a local synthetic roster; unfamiliar API requests never hit a backend. */
export async function mockAllocationRoster(
  page: Page,
  baseURL: string,
  placements: Partial<
    Pick<
      TourAllocationWorkspace,
      "targets" | "assignments" | "availability_dates" | "candidates"
    >
  > = {},
  applicantDates: Record<string, string[]> = {},
) {
  await page
    .context()
    .addCookies([{ name: "sims_session", value: "test", url: baseURL }]);
  const permissions = [
    "tour_eoi.read",
    "tour_eoi.allocate",
    "tour.manage",
    "sangat.read",
    "sevadar.read",
    "waitlist.read",
    "rotation.read",
    "id_cards.read",
    "seva_demand.read",
  ];
  const event = { id: "scroll-test", name: "Test tour", archived: false };
  const workspace = {
    events: [event],
    event_id: event.id,
    configured_sources: ["melbourne"],
    guest_feed_enabled: false,
    can_publish_event_seva: false,
    can_review_availability: false,
    targets: [],
    assignments: [],
    candidates: Array.from({ length: 100 }, (_, i) => ({
      submission_id: String(i + 1),
      display_name: `Applicant ${i + 1}`,
      identity_mode: "guest" as const,
      sevadar_id: null,
      external_reference_id: String(i + 1),
      source_centre_id: "mel",
      source_centre_name: "Melbourne",
      availability: "yes" as const,
      available_dates: applicantDates[String(i + 1)],
      unavailable_dates: null,
      attendance_12m: null,
      existing_seva: null,
      last_tour_seva: null,
    })),
    ...placements,
  } satisfies TourAllocationWorkspace;
  const responses: Record<string, unknown> = {
    "/api/v1/users/me": {
      id: "planner",
      username: "planner",
      is_national: true,
      permissions,
      national_permissions: permissions,
      roles: ["NATIONAL_ADMIN"],
    },
    "/api/v1/centres": [{ id: "mel", name: "Melbourne" }],
    "/api/v1/tour-eoi/allocation/hosts": ["melbourne"],
    "/api/v1/tour-eoi/allocation/melbourne": workspace,
  };
  await page.route("**/api/v1/**", (route) => {
    const json = responses[new URL(route.request().url()).pathname];
    return json ? route.fulfill({ json }) : route.abort();
  });
  return `/tour-eoi/allocation/melbourne/${event.id}`;
}
