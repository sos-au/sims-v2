"use client";

/**
 * Roles admin data layer — for Settings → Roles & permissions.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  RoleCatalogueResponse,
  RoleClone,
  RoleCreate,
  RoleUpdate,
  RoleAssignmentCreate,
  RoleCentresSet,
  RoleCentresResult,
  RoleAssigneeRef,
  UserRoleAssignment,
  UserRoleAssignmentPage,
} from "@/lib/api-types";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

export type { RoleAssigneeRef, UserRef } from "@/lib/api-types";

/** The five SIMS roles. `national` roles ignore centre scope. */
export const ASSIGNABLE_ROLES = [
  { name: "NATIONAL_ADMIN", label: "National admin", national: true },
  { name: "NATIONAL_VIEWER", label: "National viewer", national: true },
  { name: "CENTRE_ADMIN", label: "Centre admin", national: false },
  { name: "COORDINATOR", label: "Coordinator", national: false },
  { name: "VIEWER", label: "Viewer", national: false },
] as const;

export function roleLabel(name: string): string {
  return ASSIGNABLE_ROLES.find((r) => r.name === name)?.label ?? name;
}

async function fetchAllRolePages(
  centreSearch = "",
): Promise<RoleCatalogueResponse> {
  const pageSize = 200;
  const firstPage = await api.get<RoleCatalogueResponse>(
    "/api/v1/roles/catalogue",
    {
      params: {
        limit: pageSize,
        offset: 0,
        centre_search: centreSearch || undefined,
      },
    },
  );
  const result = firstPage.data;
  const maxPages = Math.max(1, Math.ceil(result.total / pageSize));
  for (let page = 1; page < maxPages && result.has_next; page += 1) {
    const { data } = await api.get<RoleCatalogueResponse>(
      "/api/v1/roles/catalogue",
      {
        params: {
          limit: pageSize,
          offset: page * pageSize,
          centre_search: centreSearch || undefined,
        },
      },
    );
    result.roles.push(...data.roles);
    result.has_next = data.has_next;
  }
  if (result.has_next || result.roles.length < result.total) {
    throw new Error("Role catalogue exceeds supported page limit.");
  }
  return result;
}

export function useRoleCatalogue(offset = 0, centreSearch = "") {
  return useQuery({
    queryKey: [...queryKeys.roleCatalogue, offset, centreSearch],
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const pageSize = 200;
      const { data } = await api.get<RoleCatalogueResponse>(
        "/api/v1/roles/catalogue",
        {
          params: {
            limit: pageSize,
            offset,
            centre_search: centreSearch || undefined,
          },
        },
      );
      return data;
    },
  });
}

export function useAllRoleCatalogue(enabled: boolean, centreSearch = "") {
  return useQuery({
    queryKey: [...queryKeys.roleCatalogue, "all", centreSearch],
    enabled,
    staleTime: CACHE_POLICY.reference,
    queryFn: () => fetchAllRolePages(centreSearch),
  });
}

function useRoleMutation<T>(mutationFn: (body: T) => Promise<unknown>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: queryKeys.roleCatalogue }),
        qc.invalidateQueries({ queryKey: queryKeys.currentUser }),
      ]),
  });
}

export function useCreateRole() {
  return useRoleMutation<RoleCreate>(async (body) => {
    return withTotpStepUp(async () => {
      const { data } = await api.post("/api/v1/roles", body);
      return data;
    });
  });
}

export function useUpdateRole(roleId: string) {
  return useRoleMutation<RoleUpdate>(async (body) => {
    return withTotpStepUp(async () => {
      const { data } = await api.patch(`/api/v1/roles/${roleId}`, body);
      return data;
    });
  });
}

export function useCloneRole(roleId: string) {
  return useRoleMutation<RoleClone>(async (body) => {
    return withTotpStepUp(async () => {
      const { data } = await api.post(`/api/v1/roles/${roleId}/clone`, body);
      return data;
    });
  });
}

export function useArchiveRole(roleId: string) {
  return useRoleMutation<{ reason: string; version: number }>(async (body) => {
    return withTotpStepUp(async () => {
      const { data } = await api.post(`/api/v1/roles/${roleId}/archive`, body);
      return data;
    });
  });
}

/** Users visible to role assignment, with minimal identity data. */
export function useRoleAssignees(enabled = true, search = "", offset = 0) {
  return useQuery({
    queryKey: queryKeys.roleAssignees(search, offset),
    enabled,
    staleTime: CACHE_POLICY.reference,
    queryFn: async () => {
      const { data } = await api.get<RoleAssigneeRef[]>(
        "/api/v1/users/role-assignees",
        { params: { search: search || undefined, limit: 201, offset } },
      );
      return data;
    },
  });
}

/** A user's current role assignments (enriched with role + centre names). */
export function useUserRoles(userId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.userRoles(userId),
    enabled: !!userId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const pageSize = 500;
      const firstPage = await api.get<UserRoleAssignmentPage>(
        `/api/v1/users/${userId}/roles?include_scheduled=true`,
        { params: { limit: pageSize, offset: 0 } },
      );
      const assignments = [...firstPage.data.items];
      const maxPages = Math.max(1, Math.ceil(firstPage.data.total / pageSize));
      for (
        let page = 1;
        page < maxPages && firstPage.data.has_next;
        page += 1
      ) {
        const { data } = await api.get<UserRoleAssignmentPage>(
          `/api/v1/users/${userId}/roles?include_scheduled=true`,
          { params: { limit: pageSize, offset: page * pageSize } },
        );
        assignments.push(...data.items);
        firstPage.data.has_next = data.has_next;
      }
      if (firstPage.data.has_next) {
        throw new Error("User role history exceeds supported page limit.");
      }
      if (assignments.length < firstPage.data.total) {
        throw new Error("User role history exceeds supported page limit.");
      }
      return assignments;
    },
  });
}

export function useAssignRole(userId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: RoleAssignmentCreate) => {
      return withTotpStepUp(async () => {
        const { data } = await api.post<UserRoleAssignment>(
          `/api/v1/users/${userId}/roles`,
          body,
        );
        return data;
      });
    },
    onSuccess: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: queryKeys.userRoles(userId) }),
        qc.invalidateQueries({ queryKey: queryKeys.roleCatalogue }),
        qc.invalidateQueries({ queryKey: queryKeys.roleAssigneesBase }),
        qc.invalidateQueries({ queryKey: queryKeys.currentUser }),
      ]),
  });
}

export function useSetRoleCentres(userId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      roleId,
      ...rest
    }: { roleId: string } & RoleCentresSet) => {
      return withTotpStepUp(async () => {
        const { data } = await api.put<RoleCentresResult>(
          `/api/v1/users/${userId}/roles/${roleId}/centres`,
          rest,
        );
        return data;
      });
    },
    onSuccess: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: queryKeys.userRoles(userId) }),
        qc.invalidateQueries({ queryKey: queryKeys.roleCatalogue }),
        qc.invalidateQueries({ queryKey: queryKeys.roleAssigneesBase }),
        qc.invalidateQueries({ queryKey: queryKeys.currentUser }),
      ]),
  });
}

export function useRevokeRole(userId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      assignmentId,
      reason,
    }: {
      assignmentId: string;
      reason: string;
    }) => {
      return withTotpStepUp(async () => {
        await api.delete(`/api/v1/users/${userId}/roles/${assignmentId}`, {
          data: { reason },
        });
        return assignmentId;
      });
    },
    onSuccess: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: queryKeys.userRoles(userId) }),
        qc.invalidateQueries({ queryKey: queryKeys.roleCatalogue }),
        qc.invalidateQueries({ queryKey: queryKeys.roleAssigneesBase }),
        qc.invalidateQueries({ queryKey: queryKeys.currentUser }),
      ]),
  });
}
