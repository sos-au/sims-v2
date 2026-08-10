"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { queryKeys } from "@/lib/query-keys";

export function useUploadCertificateEvidence(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { certificateId: string; file: File }) => {
      const fd = new FormData();
      fd.append("file", body.file);
      const { data } = await api.post<{
        certificate_id: string;
        file_id: string;
        original_filename?: string | null;
        size_bytes?: number | null;
      }>(
        `/api/v1/sevadars/${sevadarId}/certificates/${body.certificateId}/evidence`,
        fd,
        { headers: { "Content-Type": "multipart/form-data" } },
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.sevadar(sevadarId) });
    },
  });
}

export function useDeleteCertificateEvidence(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (certificateId: string) => {
      await api.delete(
        `/api/v1/sevadars/${sevadarId}/certificates/${certificateId}/evidence`,
      );
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.sevadar(sevadarId) });
    },
  });
}
