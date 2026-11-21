import type { CurrentUser } from "@/lib/api-types";

export const tourHosts = {
  melbourne: {
    name: "Melbourne",
    sources: "Melbourne, Adelaide, Tasmania and Darwin",
  },
  sydney: {
    name: "Sydney",
    sources:
      "All other contributing centres, excluding the Melbourne group and Perth",
  },
  perth: { name: "Perth", sources: "Perth only" },
} as const;

export type TourHost = keyof typeof tourHosts;
export const expectedSources: Record<TourHost, string[]> = {
  melbourne: ["melbourne", "adelaide", "tasmania", "darwin"],
  sydney: ["sydney", "sydney-regional", "canberra", "brisbane"],
  perth: ["perth"],
};

// Aggregate permissions can include a grant for just one centre. That is
// insufficient here: the allocation workspace combines multiple home centres.
export function mayAllocateTour(
  user?: Pick<
    CurrentUser,
    "roles" | "is_national" | "national_permissions"
  > | null,
) {
  return !!(
    user?.is_national &&
    user.roles.includes("NATIONAL_ADMIN") &&
    user.national_permissions.includes("tour_eoi.read") &&
    user.national_permissions.includes("tour.manage")
  );
}
