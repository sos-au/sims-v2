"use client";

/**
 * Waitlist detail data layer — hooks for the dedicated waitlist detail page.
 *  - GET   /waitlist/{id}                  -> WaitlistDetail (sangat person, caller, contact log)
 *  - POST  /waitlist/{id}/contact-attempts -> log a contact attempt
 *  - PATCH /waitlist/{id}                  -> assign caller / change status
 *  - GET   /users                          -> [{id, name}] for the caller picker
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  Caller,
  ContactAttempt,
  ContactAttemptCreate,
  WaitlistPatch,
  WaitlistDetail,
} from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

export type { WaitlistPatch } from "@/lib/api-types";

/** Fetch one waitlist entry by ID — enriched detail (sangat person + caller + contact log). */
export function useWaitlistEntry(entryId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.waitlist.entry(entryId),
    enabled: !!entryId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<WaitlistDetail>(
        `/api/v1/waitlist/${entryId}`,
      );
      return data;
    },
  });
}

/** Log a contact attempt against an entry; invalidates the detail so the log refreshes. */
export function useLogContactAttempt(entryId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: ContactAttemptCreate) => {
      const { data } = await api.post<ContactAttempt>(
        `/api/v1/waitlist/${entryId}/contact-attempts`,
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.waitlist.entry(entryId) });
    },
  });
}

/** Update an entry's assigned caller and/or status; primes the detail cache on success. */
export function useUpdateWaitlistEntry(entryId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: WaitlistPatch) => {
      const { data } = await api.patch<WaitlistDetail>(
        `/api/v1/waitlist/${entryId}`,
        body,
      );
      return data;
    },
    onSuccess: (data) => {
      qc.setQueryData(queryKeys.waitlist.entry(entryId), data);
      // The list shows status — keep it fresh too.
      qc.invalidateQueries({ queryKey: queryKeys.waitlist.all });
    },
  });
}

/** Assign one caller to many entries at once. Loops the per-entry PATCH (reusing
 *  the tested path) and invalidates the list so every row's caller refreshes. */
export function useBulkAssignCaller() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      ids,
      callerId,
    }: {
      ids: string[];
      callerId: string | null;
    }) => {
      await Promise.all(
        ids.map((id) =>
          api.patch(`/api/v1/waitlist/${id}`, { assigned_caller_id: callerId }),
        ),
      );
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.waitlist.all });
    },
  });
}

/** Set the sangat-level contact preference (YES / NO / UNSPECIFIED) on many
 *  entries at once — same per-entry PATCH fan-out as useBulkAssignCaller. */
export function useBulkUpdateContactPreference() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      ids,
      preference,
    }: {
      ids: string[];
      preference: string;
    }) => {
      await Promise.all(
        ids.map((id) =>
          api.patch(`/api/v1/waitlist/${id}`, {
            contact_preference: preference,
          }),
        ),
      );
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.waitlist.all });
      // The preference lives on the sangat person — drop cached details too.
      qc.invalidateQueries({ queryKey: queryKeys.waitlist.entriesAll });
    },
  });
}

/** Bulk-remove waitlist entries (status -> REMOVED, same per-entry PATCH
 *  fan-out as useBulkAssignCaller). */
export function useBulkRemoveWaitlist() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (ids: string[]) => {
      await Promise.all(
        ids.map((id) =>
          api.patch(`/api/v1/waitlist/${id}`, { status: "REMOVED" }),
        ),
      );
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.waitlist.all });
      qc.invalidateQueries({ queryKey: queryKeys.waitlist.allocated });
    },
  });
}

/** All active users as {id, name} — for the caller picker. */
export function useCallers(centreId: string | null) {
  return useQuery({
    queryKey: queryKeys.callers(centreId),
    enabled: centreId !== null,
    staleTime: CACHE_POLICY.reference,
    queryFn: async () => {
      const pageSize = 500;
      const maxPages = 201;
      const callers: Caller[] = [];
      for (let page = 0; page < maxPages; page += 1) {
        const { data, headers } = await api.get<Caller[]>("/api/v1/users", {
          params: {
            limit: pageSize,
            offset: page * pageSize,
            centre_id: centreId ?? undefined,
          },
        });
        callers.push(...data);
        if (headers["x-has-next"] !== "true") return callers;
        const nextOffset = Number(headers["x-next-offset"]);
        if (
          !Number.isSafeInteger(nextOffset) ||
          nextOffset <= page * pageSize
        ) {
          throw new Error(
            "Caller directory returned invalid pagination metadata.",
          );
        }
        if (page === maxPages - 1) {
          throw new Error("Caller directory exceeds supported page limit.");
        }
      }
      throw new Error("Caller directory exceeds supported page limit.");
    },
  });
}
