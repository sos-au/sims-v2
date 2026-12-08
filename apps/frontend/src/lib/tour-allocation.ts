import type { CurrentUser, TourAllocationCreate } from "@/lib/api-types";
import { sevaRoleLabels } from "@/lib/seva-roles";

export type TourAllocationRole = NonNullable<TourAllocationCreate["role"]>;
const standardTourRoles = {
  SEVADAR: sevaRoleLabels.SEVADAR,
  HEAD_SEVADAR: "Head Incharge",
  SECOND_INCHARGE: sevaRoleLabels.SECOND_INCHARGE,
} as const;
const tourRoleLabels = {
  ...sevaRoleLabels,
  ...standardTourRoles,
} as const satisfies Record<TourAllocationRole, string>;

const rolesByHost: Record<
  TourHost,
  Partial<Record<TourAllocationRole, string>>
> = {
  melbourne: {
    ...standardTourRoles,
    THIRD_INCHARGE: "Third IC",
    SECONDARY: "Secondary Sevadar",
  },
  perth: standardTourRoles,
  sydney: tourRoleLabels,
};

export function tourRolesForHost(host: TourHost) {
  return rolesByHost[host];
}

export function tourRoleLabel(
  host: TourHost,
  role: TourAllocationRole | null | undefined,
) {
  const value = role ?? "SEVADAR";
  return tourRolesForHost(host)[value] ?? tourRoleLabels[value];
}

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

// Granted together on any national role, these make it a national tour planner.
const NATIONAL_TOUR_PLANNER_PERMISSIONS = [
  "tour_eoi.read",
  "tour_eoi.allocate",
  "tour.manage",
] as const;

// Aggregate permissions can include a grant for just one centre. That is
// insufficient here: the allocation workspace combines multiple home centres.
export function isNationalTourPlanner(
  user?: Pick<CurrentUser, "is_national" | "national_permissions"> | null,
) {
  return !!(
    user?.is_national &&
    NATIONAL_TOUR_PLANNER_PERMISSIONS.every((permission) =>
      user.national_permissions.includes(permission),
    )
  );
}

type AllocationUser = Pick<
  CurrentUser,
  "roles" | "is_national" | "national_permissions"
> &
  Partial<Pick<CurrentUser, "permissions_by_centre">>;

export function hasCoordinatorTourAccess(user?: AllocationUser | null) {
  return (
    !!user?.roles.includes("TOUR_COORDINATOR") &&
    Object.values(user.permissions_by_centre ?? {}).some(
      (permissions) =>
        permissions.includes("tour_eoi.read") &&
        permissions.includes("tour_eoi.allocate"),
    )
  );
}

export function mayAllocateTour(user?: AllocationUser | null) {
  return isNationalTourPlanner(user) || hasCoordinatorTourAccess(user);
}

export function isTourCoordinatorOnly(
  user?: Pick<CurrentUser, "roles" | "permissions"> | null,
) {
  return (
    !!user?.roles.includes("TOUR_COORDINATOR") &&
    user.permissions.every(
      (permission) =>
        permission === "tour_eoi.read" || permission === "tour_eoi.allocate",
    )
  );
}

/** Host lists and rosters (including profile details) depend on the reader's grants. */
export function tourAccessKey(user: CurrentUser) {
  return JSON.stringify([
    user.id,
    user.roles,
    user.permissions_by_centre,
    user.national_permissions,
  ]);
}
