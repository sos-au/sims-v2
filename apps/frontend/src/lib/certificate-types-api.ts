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
import { CACHE_POLICY } from "@/lib/cache-policy";
import { centreScopeEnabled, centreScopeParams } from "@/lib/centre-scope";
import { queryKeys } from "@/lib/query-keys";

export function useCertificateTypes(
  centreId: string | null | undefined,
  includeInactive = false,
  allCentres = false,
) {
  return useQuery({
    queryKey: queryKeys.certificateTypes(centreId, includeInactive),
    enabled: centreScopeEnabled(centreId, allCentres),
    staleTime: CACHE_POLICY.reference,
    queryFn: async () => {
      const { data } = await api.get<CertificateType[]>(
        "/api/v1/certificate-types",
        {
          params: {
            ...centreScopeParams(centreId),
            include_inactive: includeInactive,
          },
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
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: queryKeys.certificateTypesAll }),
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
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: queryKeys.certificateTypesAll }),
  });
}
