"use client";

/**
 * People data layer — sevadars + waitlist hooks against the live backend.
 *  - GET /sevadars?centre_id=&category=&search=  -> { total, items: Sevadar[] }
 *  - GET /waitlist?centre_id=                     -> WaitlistEntry[]
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { useCentre } from "@/components/centre-context";
import type {
  SevadarDetail,
  SevadarListResponse,
  WaitlistListResponse,
} from "@/lib/api-types";

export interface CertificateInput {
  certificate_type_id: string;
  id_number?: string | null;
  expiry_date?: string | null;
}

export interface EmergencyContactInput {
  name: string;
  phone?: string | null;
  relationship?: string | null;
  is_primary?: boolean;
  notes?: string | null;
}

export interface SevadarUpdate {
  first_name?: string | null;
  last_name?: string | null;
  title?: string | null;
  middle_name?: string | null;
  gender?: string | null;
  mobile?: string | null;
  alt_phone?: string | null;
  email?: string | null;
  suburb?: string | null;
  contact_preference?: string | null;
  comments?: string | null;
  status?: string;
  birth_year?: number | null;
  year_initiated?: number | null;
  is_initiated?: boolean;
  induction_completed?: boolean;
  induction_completed_at?: string | null;
  verified?: boolean;
  current_occupation?: string | null;
  general_comments?: string | null;
  availability?: string[];
  language_ids?: string[];
  certificates?: CertificateInput[];
  emergency_contacts?: EmergencyContactInput[];
}

/** A catalog entry — used for languages and certificate types. */
export interface CatalogItem {
  id: string;
  name: string;
}

export interface SevadarRegister {
  /** When set, create the sevadar for this EXISTING member instead of a new one. */
  member_id?: string | null;
  centre_id: string;
  first_name: string;
  last_name?: string | null;
  title?: string | null;
  middle_name?: string | null;
  gender?: string | null;
  mobile?: string | null;
  alt_phone?: string | null;
  email?: string | null;
  suburb?: string | null;
  contact_preference?: string | null;
  comments?: string | null;
  birth_year?: number | null;
  year_initiated?: number | null;
  is_initiated?: boolean;
  induction_completed?: boolean;
  verified?: boolean;
  current_occupation?: string | null;
  general_comments?: string | null;
  status?: string;
  availability?: string[];
  language_ids?: string[];
  certificates?: CertificateInput[];
  emergency_contacts?: EmergencyContactInput[];
}

export function useRegisterSevadar() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: SevadarRegister) => {
      const { data } = await api.post<SevadarDetail>(
        "/api/v1/sevadars/register",
        body,
      );
      return data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sevadars"] }),
  });
}

export function useUpdateSevadar(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: SevadarUpdate) => {
      const { data } = await api.patch<SevadarDetail>(
        `/api/v1/sevadars/${sevadarId}`,
        body,
      );
      return data;
    },
    onSuccess: (data) => {
      qc.setQueryData(["sevadar", sevadarId], data);
      qc.invalidateQueries({ queryKey: ["sevadars"] });
    },
  });
}

/** Issue a new QR check-in token — the old one becomes revertible (one level). */
export function useRegenerateQrCode(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data } = await api.post<SevadarDetail>(
        `/api/v1/sevadars/${sevadarId}/qr-code/regenerate`,
      );
      return data;
    },
    onSuccess: (data) => qc.setQueryData(["sevadar", sevadarId], data),
  });
}

/** Swap back to the QR token held before the last regenerate. */
export function useRevertQrCode(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data } = await api.post<SevadarDetail>(
        `/api/v1/sevadars/${sevadarId}/qr-code/revert`,
      );
      return data;
    },
    onSuccess: (data) => qc.setQueryData(["sevadar", sevadarId], data),
  });
}

/** Upload/replace a member's profile photo (multipart). Photos live on the
 *  member, so both the sevadar and member views refresh. Pass the MEMBER id. */
export function useUploadMemberPhoto(memberId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      file,
      x,
      y,
      width,
      height,
    }: {
      file: File;
      x: number;
      y: number;
      width: number;
      height: number;
    }) => {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("x", String(x));
      fd.append("y", String(y));
      fd.append("width", String(width));
      fd.append("height", String(height));
      const { data } = await api.post(`/api/v1/members/${memberId}/photo`, fd, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["member", memberId] });
      qc.invalidateQueries({ queryKey: ["members"] });
      qc.invalidateQueries({ queryKey: ["sevadar"] });
      qc.invalidateQueries({ queryKey: ["sevadars"] });
    },
  });
}

/** Remove a member's profile photo (reverts to initials). Pass the MEMBER id. */
export function useDeleteMemberPhoto(memberId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data } = await api.delete(`/api/v1/members/${memberId}/photo`);
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["member", memberId] });
      qc.invalidateQueries({ queryKey: ["members"] });
      qc.invalidateQueries({ queryKey: ["sevadar"] });
      qc.invalidateQueries({ queryKey: ["sevadars"] });
    },
  });
}

export function useSevadars(params: {
  centreId: string | null;
  category?: string;
  search?: string;
  status?: string;
  gender?: string;
  initiated?: boolean | null;
  verified?: boolean | null;
  sevaAreaId?: string;
  offset?: number;
  limit?: number;
}) {
  const {
    centreId,
    category,
    search,
    status,
    gender,
    initiated,
    verified,
    sevaAreaId,
    offset = 0,
    limit = 50,
  } = params;
  return useQuery({
    queryKey: [
      "sevadars",
      centreId,
      category ?? "",
      search ?? "",
      status ?? "",
      gender ?? "",
      initiated ?? "",
      verified ?? "",
      sevaAreaId ?? "",
      offset,
      limit,
    ],
    enabled: !!centreId,
    placeholderData: (prev) => prev, // keep prior page visible while the next loads
    queryFn: async () => {
      const { data } = await api.get<SevadarListResponse>("/api/v1/sevadars", {
        params: {
          centre_id: centreId,
          ...(category && category !== "All" ? { category } : {}),
          ...(search ? { search } : {}),
          ...(status && status !== "All" ? { status } : {}),
          ...(gender ? { gender } : {}),
          ...(initiated != null ? { initiated } : {}),
          ...(verified != null ? { verified } : {}),
          ...(sevaAreaId ? { seva_area_id: sevaAreaId } : {}),
          offset,
          limit,
        },
      });
      return data;
    },
  });
}

/** Fetch one sevadar by ID — enriched, NOT centre-scoped, so a profile always loads. */
export function useSevadar(sevadarId: string | undefined) {
  return useQuery({
    queryKey: ["sevadar", sevadarId],
    enabled: !!sevadarId,
    queryFn: async () => {
      const { data } = await api.get<SevadarDetail>(
        `/api/v1/sevadars/${sevadarId}`,
      );
      return data;
    },
  });
}

/** All languages, for the edit-form language picker. Returns [{id, name}]. */
export function useLanguageCatalog() {
  return useQuery({
    queryKey: ["language-catalog"],
    staleTime: 5 * 60 * 1000,
    queryFn: async () => {
      const { data } = await api.get<CatalogItem[]>(
        "/api/v1/sevadars/language-catalog",
      );
      return data;
    },
  });
}

/** A centre's certificate types, for the edit-form certificate picker. Returns [{id, name}]. */
export function useCertTypeCatalog(centreId: string | null | undefined) {
  return useQuery({
    queryKey: ["cert-type-catalog", centreId],
    enabled: !!centreId,
    staleTime: 5 * 60 * 1000,
    queryFn: async () => {
      const { data } = await api.get<CatalogItem[]>(
        "/api/v1/sevadars/cert-type-catalog",
        {
          params: { centre_id: centreId },
        },
      );
      return data;
    },
  });
}

export function useWaitlist(params: {
  centreId: string | null;
  search?: string;
  status?: string;
  wednesdayAvailable?: boolean | null;
  isAvailable?: boolean | null;
  transportMode?: string;
  assignedCallerId?: string;
  year?: number;
  birthYear?: number;
  offset?: number;
  limit?: number;
}) {
  const {
    centreId,
    search,
    status,
    wednesdayAvailable,
    isAvailable,
    transportMode,
    assignedCallerId,
    year,
    birthYear,
    offset = 0,
    limit = 50,
  } = params;
  return useQuery({
    queryKey: [
      "waitlist",
      centreId,
      search ?? "",
      status ?? "",
      wednesdayAvailable ?? "",
      isAvailable ?? "",
      transportMode ?? "",
      assignedCallerId ?? "",
      year ?? "",
      birthYear ?? "",
      offset,
      limit,
    ],
    enabled: !!centreId,
    placeholderData: (prev) => prev,
    queryFn: async () => {
      const { data } = await api.get<WaitlistListResponse>("/api/v1/waitlist", {
        params: {
          centre_id: centreId,
          ...(search ? { search } : {}),
          ...(status && status !== "All" ? { status } : {}),
          ...(wednesdayAvailable != null
            ? { wednesday_available: wednesdayAvailable }
            : {}),
          ...(isAvailable != null ? { is_available: isAvailable } : {}),
          ...(transportMode ? { transport_mode: transportMode } : {}),
          ...(assignedCallerId ? { assigned_caller_id: assignedCallerId } : {}),
          ...(year ? { year } : {}),
          ...(birthYear ? { birth_year: birthYear } : {}),
          offset,
          limit,
        },
      });
      return data;
    },
  });
}

/** Lightweight total for the sidebar badge — scoped to the current centre. */
export function useWaitlistCount(): number {
  const { centreId } = useCentre();
  const { data } = useWaitlist({ centreId, limit: 1 });
  return data?.total ?? 0;
}
