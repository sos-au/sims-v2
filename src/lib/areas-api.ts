'use client'

/**
 * Seva-area tree hook. GET /seva-areas?category=Satsang returns the Satsang
 * root node with `.children` = the areas (used for the filter chips and the
 * generate-forms modal). We flatten to the depth-1 area names.
 */
import { useQuery } from '@tanstack/react-query'
import api from '@/lib/api'
import type { SevaAreaNode } from '@/lib/api-types'

export function useSevaAreaTree(category = 'Satsang') {
  return useQuery({
    queryKey: ['seva-areas', category],
    staleTime: Infinity,
    queryFn: async () => {
      const { data } = await api.get<SevaAreaNode[]>('/api/v1/seva-areas', {
        params: { category },
      })
      return data
    },
  })
}

/** Depth-1 area names under the category root (e.g. "Audio Visual(AV)"). */
export function useAreaNames(category = 'Satsang'): string[] {
  const { data } = useSevaAreaTree(category)
  const root = data?.[0]
  return (root?.children ?? []).map((c) => c.name)
}
