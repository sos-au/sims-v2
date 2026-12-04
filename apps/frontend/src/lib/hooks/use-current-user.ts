"use client";

/**
 * Current-user hook — fetches GET /users/me once on app load and caches it
 * (React Query), exposing the signed-in user's roles, effective permissions and
 * centre scope. This is the single source of truth the UI uses to decide what to
 * show; the backend independently enforces the same permissions on every route.
 */
import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import type { CurrentUser } from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";
import { isTourCoordinatorOnly } from "@/lib/tour-allocation";

async function fetchMe(): Promise<CurrentUser> {
  const { data } = await api.get<CurrentUser>("/api/v1/users/me");
  return data;
}

// Highest-to-lowest precedence, for the "your role" display label.
const ROLE_RANK = [
  "NATIONAL_ADMIN",
  "NATIONAL_VIEWER",
  "CENTRE_ADMIN",
  "COORDINATOR",
  "TOUR_COORDINATOR",
  "VIEWER",
];

const ROLE_LABELS: Record<string, string> = {
  NATIONAL_ADMIN: "National admin",
  NATIONAL_VIEWER: "National viewer",
  CENTRE_ADMIN: "Centre admin",
  COORDINATOR: "Coordinator",
  TOUR_COORDINATOR: "Tour Coordinator",
  VIEWER: "Viewer",
  DEV_SUPERUSER: "Developer",
};

export function useCurrentUser() {
  const query = useQuery({
    queryKey: queryKeys.currentUser,
    queryFn: fetchMe,
    staleTime: CACHE_POLICY.operational,
    retry: 1,
  });

  const me = query.data ?? null;
  const permissionSet = React.useMemo(
    () => new Set(me?.permissions ?? []),
    [me],
  );

  const can = React.useCallback(
    (perm: string | string[]) => {
      const perms = Array.isArray(perm) ? perm : [perm];
      return perms.some((p) => permissionSet.has(p));
    },
    [permissionSet],
  );

  const canInCentre = React.useCallback(
    (perm: string | string[], centreId: string | null | undefined) => {
      const perms = Array.isArray(perm) ? perm : [perm];
      // No centre (e.g. "All") → same as global can(): any effective permission.
      if (!centreId) {
        return perms.some((p) => permissionSet.has(p));
      }
      const scoped = new Set(
        me?.is_national
          ? [
              ...(me?.national_permissions ?? []),
              ...(me?.permissions_by_centre?.[centreId] ?? []),
            ]
          : (me?.permissions_by_centre?.[centreId] ?? []),
      );
      return perms.some((p) => scoped.has(p));
    },
    [me, permissionSet],
  );

  const hasRole = React.useCallback(
    (role: string | string[]) => {
      const roles = Array.isArray(role) ? role : [role];
      return roles.some((r) => (me?.roles ?? []).includes(r));
    },
    [me],
  );

  const highestRole = React.useMemo(() => {
    const roles = me?.roles ?? [];
    if (roles.includes("DEV_SUPERUSER")) return "DEV_SUPERUSER";
    const rankedRole = ROLE_RANK.find((r) => roles.includes(r));
    if (rankedRole && rankedRole !== "VIEWER") return rankedRole;
    return (
      roles.find((role) => !ROLE_RANK.includes(role)) ??
      rankedRole ??
      roles[0] ??
      null
    );
  }, [me]);

  return {
    user: me,
    roles: me?.roles ?? [],
    permissions: me?.permissions ?? [],
    centreIds: me?.centre_ids ?? [],
    isNational: me?.is_national ?? false,
    can,
    canInCentre,
    hasRole,
    highestRole,
    highestRoleLabel: highestRole
      ? (ROLE_LABELS[highestRole] ??
        me?.role_labels?.[highestRole] ??
        highestRole)
      : null,
    fullName:
      [me?.first_name, me?.last_name].filter(Boolean).join(" ").trim() ||
      me?.username ||
      me?.email ||
      "",
    /** True when the only permission held is attendance.qr (QR check-in role). */
    isQrOnly:
      !!me &&
      me.permissions.length > 0 &&
      me.permissions.every((p) => p === "attendance.qr"),
    isTourOnly: isTourCoordinatorOnly(me),
    /** True when the user has no effective permissions (pending role assignment). */
    hasNoAccess: !!me && me.permissions.length === 0,
    isLoading: query.isLoading,
    isError: query.isError,
  };
}
