"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { queryKeys } from "@/lib/query-keys";

export type CertificateVerification = {
  certificate_id: string;
  manually_verified: boolean;
  manually_verified_at?: string | null;
};

export function useVerifyCertificate(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (certificateId: string) => {
      const { data } = await api.post<CertificateVerification>(
        `/api/v1/sevadars/${sevadarId}/certificates/${certificateId}/verify`,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.sevadar(sevadarId) });
    },
  });
}

export function useUnverifyCertificate(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (certificateId: string) => {
      const { data } = await api.delete<CertificateVerification>(
        `/api/v1/sevadars/${sevadarId}/certificates/${certificateId}/verify`,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.sevadar(sevadarId) });
    },
  });
}
