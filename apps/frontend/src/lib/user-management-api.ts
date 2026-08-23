"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  AdminPasswordReset,
  UserDirectoryItem,
  UserProvisioningCentre,
  UserCreate,
  UserCreateResponse,
  UserStatusUpdate,
} from "@/lib/api-types";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { queryKeys } from "@/lib/query-keys";

export function useUserDirectory(enabled = true, search = "", offset = 0) {
  return useQuery({
    queryKey: queryKeys.userDirectory(search, offset),
    enabled,
    queryFn: async () => {
      const { data } = await api.get<UserDirectoryItem[]>(
        "/api/v1/users/directory",
        { params: { search: search || undefined, limit: 201, offset } },
      );
      return data;
    },
  });
}

export function useUserProvisioningCentres(enabled = true, search = "") {
  return useQuery({
    queryKey: [...queryKeys.userProvisioningCentres, search],
    enabled,
    queryFn: async () => {
      const { data } = await api.get<UserProvisioningCentre[]>(
        "/api/v1/users/provisioning-centres",
        { params: { search: search || undefined } },
      );
      return data;
    },
  });
}

export function useCreateUser() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: UserCreate) =>
      withTotpStepUp(async () => {
        const { data } = await api.post<UserCreateResponse>(
          "/api/v1/users",
          body,
        );
        return data;
      }),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.users }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.roleAssigneesBase,
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.userDirectoryBase,
        }),
        queryClient.invalidateQueries({ queryKey: queryKeys.callersBase }),
        queryClient.invalidateQueries({ queryKey: queryKeys.currentUser }),
      ]),
  });
}

export function useResetUserPassword(userId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: AdminPasswordReset) =>
      withTotpStepUp(async () => {
        const { data } = await api.post(
          `/api/v1/users/${userId}/password`,
          body,
        );
        return data;
      }),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.users }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.roleAssigneesBase,
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.userDirectoryBase,
        }),
        queryClient.invalidateQueries({ queryKey: queryKeys.callersBase }),
        queryClient.invalidateQueries({ queryKey: queryKeys.currentUser }),
      ]),
  });
}

export function useUpdateUserStatus(userId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: UserStatusUpdate) =>
      withTotpStepUp(async () => {
        const { data } = await api.patch<UserDirectoryItem>(
          `/api/v1/users/${userId}/status`,
          body,
        );
        return data;
      }),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.users }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.roleAssigneesBase,
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.userDirectoryBase,
        }),
        queryClient.invalidateQueries({ queryKey: queryKeys.callersBase }),
        queryClient.invalidateQueries({ queryKey: queryKeys.currentUser }),
      ]),
  });
}
