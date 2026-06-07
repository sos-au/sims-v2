'use client'

/**
 * Attendance data layer — a sevadar's attendance history + recording.
 *  - GET  /sevadars/{id}/attendance  -> { total, summary, items }
 *  - POST /sevadars/{id}/attendance  -> record one attendance row (check-in)
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import type { AttendanceCreate, AttendanceListResponse, AttendanceRecord } from '@/lib/api-types'

export function useAttendance(
  sevadarId: string | undefined,
  params?: { limit?: number; offset?: number },
) {
  const { limit = 100, offset = 0 } = params ?? {}
  return useQuery({
    queryKey: ['attendance', sevadarId, limit, offset],
    enabled: !!sevadarId,
    queryFn: async () => {
      const { data } = await api.get<AttendanceListResponse>(
        `/api/v1/sevadars/${sevadarId}/attendance`,
        { params: { limit, offset } },
      )
      return data
    },
  })
}

export function useRecordAttendance(sevadarId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (body: AttendanceCreate) => {
      const { data } = await api.post<AttendanceRecord>(
        `/api/v1/sevadars/${sevadarId}/attendance`,
        body,
      )
      return data
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ['attendance', sevadarId] }),
  })
}
