'use client'

/**
 * Waitlist detail data layer — hooks for the dedicated waitlist detail page.
 *  - GET   /waitlist/{id}                  -> WaitlistDetail (member, caller, contact log)
 *  - POST  /waitlist/{id}/contact-attempts -> log a contact attempt
 *  - PATCH /waitlist/{id}                  -> assign caller / change status
 *  - GET   /users                          -> [{id, name}] for the caller picker
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import type {
  Caller,
  ContactAttempt,
  ContactAttemptCreate,
  WaitlistDetail,
  WaitlistListResponse,
} from '@/lib/api-types'

/** Editable waitlist fields (kept local; superset of api-types' WaitlistEntryUpdate). */
export interface WaitlistPatch {
  assigned_caller_id?: string | null
  status?: string
  wednesday_available?: boolean | null
  is_available?: boolean | null
  transport_mode?: string | null
  has_family_dependent?: boolean | null
  family_arrangement?: string | null
  planned_leave_6m?: boolean | null
}

/** Fetch one waitlist entry by ID — enriched detail (member + caller + contact log). */
export function useWaitlistEntry(entryId: string | undefined) {
  return useQuery({
    queryKey: ['waitlist-entry', entryId],
    enabled: !!entryId,
    queryFn: async () => {
      const { data } = await api.get<WaitlistDetail>(`/api/v1/waitlist/${entryId}`)
      return data
    },
  })
}

/** Log a contact attempt against an entry; invalidates the detail so the log refreshes. */
export function useLogContactAttempt(entryId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (body: ContactAttemptCreate) => {
      const { data } = await api.post<ContactAttempt>(
        `/api/v1/waitlist/${entryId}/contact-attempts`,
        body
      )
      return data
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['waitlist-entry', entryId] })
    },
  })
}

/** Update an entry's assigned caller and/or status; primes the detail cache on success. */
export function useUpdateWaitlistEntry(entryId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (body: WaitlistPatch) => {
      const { data } = await api.patch<WaitlistDetail>(`/api/v1/waitlist/${entryId}`, body)
      return data
    },
    onSuccess: (data) => {
      qc.setQueryData(['waitlist-entry', entryId], data)
      // The list shows status — keep it fresh too.
      qc.invalidateQueries({ queryKey: ['waitlist'] })
    },
  })
}

/** Assign one caller to many entries at once. Loops the per-entry PATCH (reusing
 *  the tested path) and invalidates the list so every row's caller refreshes. */
export function useBulkAssignCaller() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({ ids, callerId }: { ids: string[]; callerId: string | null }) => {
      await Promise.all(
        ids.map((id) => api.patch(`/api/v1/waitlist/${id}`, { assigned_caller_id: callerId })),
      )
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['waitlist'] })
    },
  })
}

export interface AllocatedWaitlistEntry {
  id: string
  name: string
}

/**
 * Every non-removed waitlist entry (across the whole centre, not just the
 * current page) whose most recent rotation allocation is in a CONFIRMED
 * cycle — the "safe to remove" set for the bulk "Remove allocated" action.
 * Pages through the full list (backend caps a single page at 200) since the
 * count can exceed one page.
 */
export function useAllocatedWaitlistEntries(centreId: string | null) {
  return useQuery({
    queryKey: ['waitlist-allocated', centreId],
    enabled: !!centreId,
    queryFn: async () => {
      const PAGE = 200
      let offset = 0
      const matches: AllocatedWaitlistEntry[] = []
      for (;;) {
        const { data } = await api.get<WaitlistListResponse>('/api/v1/waitlist', {
          params: { centre_id: centreId, offset, limit: PAGE },
        })
        for (const w of data.items) {
          if (w.allocation?.cycle_status === 'CONFIRMED') {
            matches.push({ id: w.id, name: `${w.first_name ?? ''} ${w.last_name ?? ''}`.trim() })
          }
        }
        offset += PAGE
        if (offset >= data.total) break
      }
      return matches
    },
  })
}

/** Bulk-remove waitlist entries (status -> REMOVED, same per-entry PATCH
 *  fan-out as useBulkAssignCaller). */
export function useBulkRemoveWaitlist() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (ids: string[]) => {
      await Promise.all(ids.map((id) => api.patch(`/api/v1/waitlist/${id}`, { status: 'REMOVED' })))
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['waitlist'] })
      qc.invalidateQueries({ queryKey: ['waitlist-allocated'] })
    },
  })
}

/** All active users as {id, name} — for the caller picker. */
export function useCallers() {
  return useQuery({
    queryKey: ['callers'],
    staleTime: 5 * 60 * 1000,
    queryFn: async () => {
      const { data } = await api.get<Caller[]>('/api/v1/users')
      return data
    },
  })
}
