"use client";

/**
 * Sevadar documents data layer.
 *  - GET/POST/PATCH /sevadar-document-types  -> the admin-managed document-type catalog, scoped per centre
 *  - GET/POST/DELETE /sevadars/{id}/documents -> a sevadar's uploaded documents
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  DocumentType,
  DocumentTypeCreate,
  DocumentTypeUpdate,
  SevadarDocumentRecord,
} from "@/lib/api-types";

export function useDocumentTypes(
  centreId: string | null | undefined,
  includeInactive = false,
) {
  return useQuery({
    queryKey: ["sevadar-document-types", centreId, includeInactive],
    enabled: !!centreId,
    queryFn: async () => {
      const { data } = await api.get<DocumentType[]>(
        "/api/v1/sevadar-document-types",
        {
          params: { centre_id: centreId, include_inactive: includeInactive },
        },
      );
      return data;
    },
  });
}

export function useCreateDocumentType() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: DocumentTypeCreate) => {
      const { data } = await api.post<DocumentType>(
        "/api/v1/sevadar-document-types",
        body,
      );
      return data;
    },
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["sevadar-document-types"] }),
  });
}

export function useUpdateDocumentType(typeId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: DocumentTypeUpdate) => {
      const { data } = await api.patch<DocumentType>(
        `/api/v1/sevadar-document-types/${typeId}`,
        body,
      );
      return data;
    },
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["sevadar-document-types"] }),
  });
}

export function useSevadarDocuments(sevadarId: string | undefined) {
  return useQuery({
    queryKey: ["sevadar-documents", sevadarId],
    enabled: !!sevadarId,
    queryFn: async () => {
      const { data } = await api.get<SevadarDocumentRecord[]>(
        `/api/v1/sevadars/${sevadarId}/documents`,
      );
      return data;
    },
  });
}

export function useUploadSevadarDocument(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: {
      file: File;
      documentTypeId: string;
      documentDate?: string | null;
    }) => {
      const fd = new FormData();
      fd.append("file", body.file);
      fd.append("document_type_id", body.documentTypeId);
      if (body.documentDate) fd.append("document_date", body.documentDate);
      const { data } = await api.post<SevadarDocumentRecord>(
        `/api/v1/sevadars/${sevadarId}/documents`,
        fd,
        { headers: { "Content-Type": "multipart/form-data" } },
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["sevadar-documents", sevadarId] });
      qc.invalidateQueries({
        queryKey: ["sevadar-document-checklist", sevadarId],
      });
      qc.invalidateQueries({ queryKey: ["sevadar", sevadarId] });
    },
  });
}

export function useDeleteSevadarDocument(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (documentId: string) => {
      await api.delete(`/api/v1/sevadars/${sevadarId}/documents/${documentId}`);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["sevadar-documents", sevadarId] });
      qc.invalidateQueries({
        queryKey: ["sevadar-document-checklist", sevadarId],
      });
      qc.invalidateQueries({ queryKey: ["sevadar", sevadarId] });
    },
  });
}

export function useSevadarDocumentChecklist(sevadarId: string | undefined) {
  return useQuery({
    queryKey: ["sevadar-document-checklist", sevadarId],
    enabled: !!sevadarId,
    queryFn: async () => {
      const { data } = await api.get<
        Array<{
          document_type_id: string;
          document_type_name: string;
          document_type_code?: string | null;
          is_required: boolean;
          requires_expiry: boolean;
          status: string;
          document_id?: string | null;
          expiry_date?: string | null;
          next_action: string;
        }>
      >(`/api/v1/sevadars/${sevadarId}/document-checklist`);
      return data;
    },
  });
}
