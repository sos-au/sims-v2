"use client";

/**
 * Sangat data layer — sangat people + households against live backend.
 *  - GET /sangat?centre_id=&search=&filter=  -> { total, items: SangatListItem[] }
 *  - GET /families?centre_id=&search=         -> FamilyItem[]
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  FamilyItem,
  SangatCreate,
  SangatDetail,
  SangatUpdate,
  SangatListResponse,
} from "@/lib/api-types";

export type { SangatCreate, SangatUpdate } from "@/lib/api-types";

export type SangatFilter = "all" | "sevadars" | "non_sevadars";

/** Create a new sangat person (POST /sangat). Mirrors useRegisterSevadar. */
export function useCreateSangat() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: SangatCreate) => {
      const { data } = await api.post<SangatDetail>("/api/v1/sangat", body);
      return data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sangats"] }),
  });
}

/** Update one sangat person (PATCH /sangat/{id}). Mirrors useUpdateSevadar. */
export function useUpdateSangat(sangatId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: SangatUpdate) => {
      const { data } = await api.patch<SangatDetail>(
        `/api/v1/sangat/${sangatId}`,
        body,
      );
      return data;
    },
    onSuccess: (data) => {
      qc.setQueryData(["sangat", sangatId], data);
      qc.invalidateQueries({ queryKey: ["sangat", sangatId] });
      qc.invalidateQueries({ queryKey: ["sangats"] });
    },
  });
}

export function useSangat(sangatId: string | undefined) {
  return useQuery({
    queryKey: ["sangat", sangatId],
    enabled: !!sangatId,
    queryFn: async () => {
      const { data } = await api.get<SangatDetail>(
        `/api/v1/sangat/${sangatId}`,
      );
      return data;
    },
  });
}

export function useSangats(params: {
  centreId: string | null;
  search?: string;
  filter?: SangatFilter;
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
      "sangats",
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
      const { data } = await api.get<SangatListResponse>("/api/v1/sangat", {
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

/** Assign sangat person to family. Join existing id, or create with suburb. */
export function useAssignFamily(sangatId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: {
      family_id?: string | null;
      suburb?: string;
      state?: string;
      postcode?: string;
      comments?: string;
    }) => {
      const { data } = await api.post<SangatDetail>(
        `/api/v1/sangat/${sangatId}/family`,
        body,
      );
      return data;
    },
    onSuccess: (data) => {
      qc.setQueryData(["sangat", sangatId], data);
      qc.invalidateQueries({ queryKey: ["sangat", sangatId] });
      qc.invalidateQueries({ queryKey: ["sangats"] });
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
