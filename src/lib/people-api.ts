'use client'

/**
 * People data layer — sevadars + waitlist hooks against the live backend.
 *  - GET /sevadars?centre_id=&category=&search=  -> { total, items: Sevadar[] }
 *  - GET /waitlist?centre_id=                     -> WaitlistEntry[]
 */
import { useQuery } from '@tanstack/react-query'
import api from '@/lib/api'
import { useCentre } from '@/components/centre-context'
import type { SevadarDetail, SevadarListResponse, WaitlistEntry } from '@/lib/api-types'

export function useSevadars(params: {
  centreId: string | null
  category?: string
  search?: string
}) {
  const { centreId, category, search } = params
  return useQuery({
    queryKey: ['sevadars', centreId, category ?? '', search ?? ''],
    enabled: !!centreId,
    queryFn: async () => {
      const { data } = await api.get<SevadarListResponse>('/api/v1/sevadars', {
        params: {
          centre_id: centreId,
          ...(category && category !== 'All' ? { category } : {}),
          ...(search ? { search } : {}),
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
