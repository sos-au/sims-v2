'use client'

/**
 * Certificate & license type catalog data layer.
 *  - GET/POST/PATCH /certificate-types -> the admin-managed catalog
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'

export interface CertificateType {
  id: string
  name: string
  requires_id_number: boolean
  requires_expiry: boolean
  show_on_report: boolean
  is_active: boolean
}

export interface CertificateTypeCreate {
  name: string
  requires_id_number?: boolean
  requires_expiry?: boolean
  show_on_report?: boolean
}

export interface CertificateTypeUpdate {
  name?: string
  requires_id_number?: boolean
  requires_expiry?: boolean
  show_on_report?: boolean
  is_active?: boolean
}

export function useCertificateTypes(includeInactive = false) {
  return useQuery({
    queryKey: ['certificate-types', includeInactive],
    queryFn: async () => {
      const { data } = await api.get<CertificateType[]>('/api/v1/certificate-types', {
        params: { include_inactive: includeInactive },
      })
      return data
    },
  })
}

export function useCreateCertificateType() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (body: CertificateTypeCreate) => {
      const { data } = await api.post<CertificateType>('/api/v1/certificate-types', body)
      return data
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ['certificate-types'] }),
  })
}

export function useUpdateCertificateType(typeId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (body: CertificateTypeUpdate) => {
      const { data } = await api.patch<CertificateType>(
        `/api/v1/certificate-types/${typeId}`,
        body,
      )
      return data
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ['certificate-types'] }),
  })
}
