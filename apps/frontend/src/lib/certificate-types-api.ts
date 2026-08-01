"use client";

/**
 * Certificate & license type catalog data layer.
 *  - GET/POST/PATCH /certificate-types -> the admin-managed catalog, scoped per centre
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  CertificateType,
  CertificateTypeCreate,
  CertificateTypeUpdate,
} from "@/lib/api-types";

export function useCertificateTypes(
  centreId: string | null | undefined,
  includeInactive = false,
) {
  return useQuery({
    queryKey: ["certificate-types", centreId, includeInactive],
    enabled: !!centreId,
    queryFn: async () => {
      const { data } = await api.get<CertificateType[]>(
        "/api/v1/certificate-types",
        {
          params: { centre_id: centreId, include_inactive: includeInactive },
        },
      );
      return data;
    },
  });
}

export function useCreateCertificateType() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: CertificateTypeCreate) => {
      const { data } = await api.post<CertificateType>(
        "/api/v1/certificate-types",
        body,
      );
      return data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["certificate-types"] }),
  });
}

export function useUpdateCertificateType(typeId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: CertificateTypeUpdate) => {
      const { data } = await api.patch<CertificateType>(
        `/api/v1/certificate-types/${typeId}`,
        body,
      );
      return data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["certificate-types"] }),
  });
}
