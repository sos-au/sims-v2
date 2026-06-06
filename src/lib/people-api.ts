'use client'

/**
 * People data layer — sevadars + waitlist hooks against the live backend.
 *  - GET /sevadars?centre_id=&category=&search=  -> { total, items: Sevadar[] }
 *  - GET /waitlist?centre_id=                     -> WaitlistEntry[]
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { useCentre } from '@/components/centre-context'
import type { SevadarDetail, SevadarListResponse, WaitlistEntry } from '@/lib/api-types'

export interface SevadarUpdate {
  first_name?: string | null
  last_name?: string | null
  gender?: string | null
  mobile?: string | null
  alt_phone?: string | null
  email?: string | null
  status?: string
  birth_year?: number | null
  current_occupation?: string | null
  previous_occupation?: string | null
}

export interface SevadarRegister {
  centre_id: string
  first_name: string
  last_name?: string | null
  gender?: string | null
  mobile?: string | null
  alt_phone?: string | null
  email?: string | null
  birth_year?: number | null
  current_occupation?: string | null
  status?: string
}

export function useRegisterSevadar() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (body: SevadarRegister) => {
      const { data } = await api.post<SevadarDetail>('/api/v1/sevadars/register', body)
      return data
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ['sevadars'] }),
  })
}

export function useUpdateSevadar(sevadarId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (body: SevadarUpdate) => {
      const { data } = await api.patch<SevadarDetail>(`/api/v1/sevadars/${sevadarId}`, body)
      return data
    },
    onSuccess: (data) => {
      qc.setQueryData(['sevadar', sevadarId], data)
      qc.invalidateQueries({ queryKey: ['sevadars'] })
    },
  })
}

export function useSevadars(params: {
  centreId: string | null
  category?: string
  search?: string
  status?: string
  offset?: number
  limit?: number
}) {
  const { centreId, category, search, status, offset = 0, limit = 50 } = params
  return useQuery({
    queryKey: ['sevadars', centreId, category ?? '', search ?? '', status ?? '', offset, limit],
    enabled: !!centreId,
    placeholderData: (prev) => prev, // keep prior page visible while the next loads
    queryFn: async () => {
      const { data } = await api.get<SevadarListResponse>('/api/v1/sevadars', {
        params: {
          centre_id: centreId,
          ...(category && category !== 'All' ? { category } : {}),
          ...(search ? { search } : {}),
          ...(status && status !== 'All' ? { status } : {}),
          offset,
          limit,
        },
      })
      return data
    },
  })
}

/** Fetch one sevadar by ID — enriched, NOT centre-scoped, so a profile always loads. */
export function useSevadar(sevadarId: string | undefined) {
  return useQuery({
    queryKey: ['sevadar', sevadarId],
    enabled: !!sevadarId,
    queryFn: async () => {
      const { data } = await api.get<SevadarDetail>(`/api/v1/sevadars/${sevadarId}`)
      return data
    },
  })
}

export function useWaitlist(centreId: string | null) {
  return useQuery({
    queryKey: ['waitlist', centreId],
    enabled: !!centreId,
    queryFn: async () => {
      const { data } = await api.get<WaitlistEntry[]>('/api/v1/waitlist', {
        params: { centre_id: centreId },
      })
      return data
    },
  })
}

/** Lightweight count for the sidebar badge — scoped to the current centre. */
export function useWaitlistCount(): number {
  const { centreId } = useCentre()
  const { data } = useWaitlist(centreId)
  return data?.length ?? 0
}
