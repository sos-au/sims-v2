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
  UserRef,
  UserRoleAssignment,
} from "@/lib/api-types";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

export type { UserRef } from "@/lib/api-types";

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

export function useRoleCatalogue() {
  return useQuery({
    queryKey: queryKeys.roleCatalogue,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<RoleCatalogueResponse>(
        "/api/v1/roles/catalogue",
      );
      return data;
    },
  });
}

function useRoleMutation<T>(mutationFn: (body: T) => Promise<unknown>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: queryKeys.roleCatalogue }),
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
  return useRoleMutation<{ reason: string }>(async (body) => {
    return withTotpStepUp(async () => {
      const { data } = await api.post(`/api/v1/roles/${roleId}/archive`, body);
      return data;
    });
  });
}

/** All active users as {id, name}. */
export function useUsers(enabled = true) {
  return useQuery({
    queryKey: queryKeys.users,
    enabled,
    staleTime: CACHE_POLICY.reference,
    queryFn: async () => {
      const { data } = await api.get<UserRef[]>("/api/v1/users");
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
      const { data } = await api.get<UserRoleAssignment[]>(
        `/api/v1/users/${userId}/roles`,
      );
      return data;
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
      ]),
  });
}

export function useRevokeRole(userId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (assignmentId: string) => {
      return withTotpStepUp(async () => {
        await api.delete(`/api/v1/users/${userId}/roles/${assignmentId}`);
        return assignmentId;
      });
    },
    onSuccess: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: queryKeys.userRoles(userId) }),
        qc.invalidateQueries({ queryKey: queryKeys.roleCatalogue }),
      ]),
  });
}
