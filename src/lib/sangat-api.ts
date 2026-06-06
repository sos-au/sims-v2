'use client'

/**
 * Sangat data layer — community members + households against the live backend.
 *  - GET /members?centre_id=&search=&filter=  -> { total, items: MemberListItem[] }
 *  - GET /families?centre_id=&search=         -> FamilyItem[]
 */
import { useQuery } from '@tanstack/react-query'
import api from '@/lib/api'
import type { FamilyItem, MemberDetail, MembersResponse } from '@/lib/api-types'

export type MemberFilter = 'all' | 'sevadars' | 'non_sevadars'

export function useMember(memberId: string | undefined) {
  return useQuery({
    queryKey: ['member', memberId],
    enabled: !!memberId,
    queryFn: async () => {
      const { data } = await api.get<MemberDetail>(`/api/v1/members/${memberId}`)
      return data
    },
  })
}

export function useMembers(params: {
  centreId: string | null
  search?: string
  filter?: MemberFilter
  offset?: number
  limit?: number
}) {
  const { centreId, search, filter = 'all', offset = 0, limit = 50 } = params
  return useQuery({
    queryKey: ['members', centreId, search ?? '', filter, offset, limit],
    enabled: !!centreId,
    placeholderData: (prev) => prev,
    queryFn: async () => {
      const { data } = await api.get<MembersResponse>('/api/v1/members', {
        params: {
          centre_id: centreId,
          ...(search ? { search } : {}),
          ...(filter !== 'all' ? { filter } : {}),
          offset,
          limit,
        },
      })
      return data
    },
  })
}

export function useFamilies(params: { centreId: string | null; search?: string }) {
  const { centreId, search } = params
  return useQuery({
    queryKey: ['families', centreId, search ?? ''],
    enabled: !!centreId,
    queryFn: async () => {
      const { data } = await api.get<FamilyItem[]>('/api/v1/families', {
        params: { centre_id: centreId, ...(search ? { search } : {}) },
      })
      return data
    },
  })
}
