"use client";

/**
 * Sangat data layer — community members + households against the live backend.
 *  - GET /members?centre_id=&search=&filter=  -> { total, items: MemberListItem[] }
 *  - GET /families?centre_id=&search=         -> FamilyItem[]
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  FamilyItem,
  MemberDetail,
  MembersResponse,
} from "@/lib/api-types";

export type MemberFilter = "all" | "sevadars" | "non_sevadars";

export interface MemberUpdate {
  first_name?: string | null;
  last_name?: string | null;
  title?: string | null;
  middle_name?: string | null;
  gender?: string | null;
  mobile?: string | null;
  alt_phone?: string | null;
  email?: string | null;
  status?: string;
  comments?: string | null;
  contact_preference?: string | null;
  suburb?: string | null;
  birth_year?: number | null;
  current_occupation?: string | null;
  on_waitlist?: boolean;
}

export interface MemberCreate {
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
  current_occupation?: string | null;
  on_waitlist?: boolean;
}

/** Create a new sangat member (POST /members). Mirrors useRegisterSevadar. */
export function useCreateMember() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: MemberCreate) => {
      const { data } = await api.post<MemberDetail>("/api/v1/members", body);
      return data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["members"] }),
  });
}

/** Update one member (PATCH /members/{id}). Mirrors useUpdateSevadar. */
export function useUpdateMember(memberId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: MemberUpdate) => {
      const { data } = await api.patch<MemberDetail>(
        `/api/v1/members/${memberId}`,
        body,
      );
      return data;
    },
    onSuccess: (data) => {
      qc.setQueryData(["member", memberId], data);
      qc.invalidateQueries({ queryKey: ["member", memberId] });
      qc.invalidateQueries({ queryKey: ["members"] });
    },
  });
}

export function useMember(memberId: string | undefined) {
  return useQuery({
    queryKey: ["member", memberId],
    enabled: !!memberId,
    queryFn: async () => {
      const { data } = await api.get<MemberDetail>(
        `/api/v1/members/${memberId}`,
      );
      return data;
    },
  });
}

export function useMembers(params: {
  centreId: string | null;
  search?: string;
  filter?: MemberFilter;
  gender?: string;
  status?: string;
  suburb?: string;
  onWaitlist?: boolean | null;
  offset?: number;
  limit?: number;
}) {
  const {
    centreId,
    search,
    filter = "all",
    gender,
    status,
    suburb,
    onWaitlist,
    offset = 0,
    limit = 50,
  } = params;
  return useQuery({
    queryKey: [
      "members",
      centreId,
      search ?? "",
      filter,
      gender ?? "",
      status ?? "",
      suburb ?? "",
      onWaitlist ?? "",
      offset,
      limit,
    ],
    enabled: !!centreId,
    placeholderData: (prev) => prev,
    queryFn: async () => {
      const { data } = await api.get<MembersResponse>("/api/v1/members", {
        params: {
          centre_id: centreId,
          ...(search ? { search } : {}),
          ...(filter !== "all" ? { filter } : {}),
          ...(gender ? { gender } : {}),
          ...(status && status !== "All" ? { status } : {}),
          ...(suburb ? { suburb } : {}),
          ...(onWaitlist != null ? { on_waitlist: onWaitlist } : {}),
          offset,
          limit,
        },
      });
      return data;
    },
  });
}

/** Assign the member to a family — pass a family id to join one, or null to mint a new UUID family. */
export function useAssignFamily(memberId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (family_id: string | null) => {
      const { data } = await api.post<MemberDetail>(
        `/api/v1/members/${memberId}/family`,
        { family_id },
      );
      return data;
    },
    onSuccess: (data) => {
      qc.setQueryData(["member", memberId], data);
      qc.invalidateQueries({ queryKey: ["member", memberId] });
      qc.invalidateQueries({ queryKey: ["members"] });
      qc.invalidateQueries({ queryKey: ["families"] });
    },
  });
}

export function useFamilies(params: {
  centreId: string | null;
  search?: string;
}) {
  const { centreId, search } = params;
  return useQuery({
    queryKey: ["families", centreId, search ?? ""],
    enabled: !!centreId,
    queryFn: async () => {
      const { data } = await api.get<FamilyItem[]>("/api/v1/families", {
        params: { centre_id: centreId, ...(search ? { search } : {}) },
      });
      return data;
    },
  });
}
