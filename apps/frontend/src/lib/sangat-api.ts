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
  SangatStatus,
  SangatUpdate,
  SangatListResponse,
  PhoneTreeFile,
} from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { centreScopeEnabled, centreScopeParams } from "@/lib/centre-scope";
import { queryKeys } from "@/lib/query-keys";

export type { SangatCreate, SangatStatus, SangatUpdate } from "@/lib/api-types";

export type SangatFilter = "all" | "sevadars" | "non_sevadars";

export const SANGAT_STATUS_LABELS: Record<SangatStatus, string> = {
  ACTIVE: "Active",
  INACTIVE: "Inactive",
  LEFT_COUNTRY: "Left country",
  OPTOUT: "Opted out",
  MOVED_INTERSTATE: "Moved interstate",
  UNREACHABLE_BY_PHONE: "Unreachable by phone",
};

export const SANGAT_STATUS_OPTIONS = (
  Object.entries(SANGAT_STATUS_LABELS) as [SangatStatus, string][]
).map(([value, label]) => ({ value, label }));

function invalidatePhoneTreeCaches(
  qc: ReturnType<typeof useQueryClient>,
  sangatId?: string,
) {
  if (sangatId) qc.invalidateQueries({ queryKey: queryKeys.sangat(sangatId) });
  qc.invalidateQueries({ queryKey: queryKeys.sangatAll });
  qc.invalidateQueries({ queryKey: queryKeys.sangats.all });
  qc.invalidateQueries({ queryKey: queryKeys.familiesAll });
}

/** Create a new sangat person (POST /sangat). Mirrors useRegisterSevadar. */
export function useCreateSangat() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: SangatCreate) => {
      const { data } = await api.post<SangatDetail>("/api/v1/sangat", body);
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.sangats.all });
      qc.invalidateQueries({ queryKey: queryKeys.familiesAll });
      qc.invalidateQueries({ queryKey: queryKeys.waitlist.all });
      qc.invalidateQueries({ queryKey: queryKeys.waitlist.entriesAll });
      qc.invalidateQueries({ queryKey: queryKeys.sevadars.all });
      qc.invalidateQueries({ queryKey: queryKeys.familySuburbsAll });
    },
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
      qc.setQueryData(queryKeys.sangat(sangatId), data);
      qc.invalidateQueries({ queryKey: queryKeys.sangat(sangatId) });
      qc.invalidateQueries({ queryKey: queryKeys.sangats.all });
      qc.invalidateQueries({ queryKey: queryKeys.waitlist.all });
      qc.invalidateQueries({ queryKey: queryKeys.waitlist.entriesAll });
      qc.invalidateQueries({ queryKey: queryKeys.sevadars.all });
      qc.invalidateQueries({ queryKey: queryKeys.idCards.all });
    },
  });
}

export function useSangat(sangatId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.sangat(sangatId),
    enabled: !!sangatId,
    staleTime: CACHE_POLICY.operational,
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
  allCentres?: boolean;
  search?: string;
  filter?: SangatFilter;
  gender?: string;
  status?: SangatStatus;
  suburb?: string;
  onWaitlist?: boolean | null;
  contactable?: boolean | null;
  onePerFamily?: boolean;
  offset?: number;
  limit?: number;
}) {
  const {
    centreId,
    allCentres = false,
    search,
    filter = "all",
    gender,
    status,
    suburb,
    onWaitlist,
    contactable,
    onePerFamily = false,
    offset = 0,
    limit = 50,
  } = params;
  return useQuery({
    queryKey: queryKeys.sangats.list(
      centreId,
      search ?? "",
      filter,
      gender ?? "",
      status ?? "",
      suburb ?? "",
      onWaitlist ?? "",
      contactable ?? "",
      onePerFamily,
      offset,
      limit,
    ),
    enabled: centreScopeEnabled(centreId, allCentres),
    staleTime: CACHE_POLICY.operational,
    placeholderData: (prev) => prev,
    queryFn: async () => {
      const { data } = await api.get<SangatListResponse>("/api/v1/sangat", {
        params: {
          ...centreScopeParams(centreId),
          ...(search ? { search } : {}),
          ...(filter !== "all" ? { filter } : {}),
          ...(gender ? { gender } : {}),
          ...(status ? { status } : {}),
          ...(suburb ? { suburb } : {}),
          ...(onWaitlist != null ? { on_waitlist: onWaitlist } : {}),
          ...(contactable != null ? { contactable } : {}),
          ...(onePerFamily ? { one_per_family: true } : {}),
          offset,
          limit,
        },
      });
      return data;
    },
  });
}

export async function downloadSangatListCsv(params: {
  centreId?: string | null;
  search?: string;
  filter?: SangatFilter;
  gender?: string;
  status?: SangatStatus;
  suburb?: string;
  onWaitlist?: boolean | null;
}): Promise<void> {
  const res = await api.get("/api/v1/sangat/export", {
    params: {
      centre_id: params.centreId || undefined,
      ...(params.search ? { search: params.search } : {}),
      ...(params.filter && params.filter !== "all"
        ? { filter: params.filter }
        : {}),
      ...(params.gender ? { gender: params.gender } : {}),
      ...(params.status ? { status: params.status } : {}),
      ...(params.suburb ? { suburb: params.suburb } : {}),
      ...(params.onWaitlist != null ? { on_waitlist: params.onWaitlist } : {}),
    },
    responseType: "blob",
  });
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename = (match && decodeURIComponent(match[1])) || "sangat_list.csv";
  const url = window.URL.createObjectURL(res.data as Blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

/** Download a server-validated selected Sangat CSV (Plan 30). */
export async function downloadSelectedSangatCsv(
  centreId: string,
  ids: string[],
): Promise<void> {
  const res = await api.post(
    "/api/v1/sangat/bulk/export",
    { centre_id: centreId, ids },
    { responseType: "blob" },
  );
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename =
    (match && decodeURIComponent(match[1])) || "sangat_selected.csv";
  const url = window.URL.createObjectURL(res.data as Blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.URL.revokeObjectURL(url);
}

/** Download families/households matching suburb search (Spec 10 EXP-03). */
export async function downloadFamilyListCsv(params: {
  centreId?: string | null;
  search?: string;
}): Promise<void> {
  const res = await api.get("/api/v1/families/export", {
    params: {
      centre_id: params.centreId || undefined,
      ...(params.search ? { search: params.search } : {}),
    },
    responseType: "blob",
  });
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename = (match && decodeURIComponent(match[1])) || "family_list.csv";
  const url = window.URL.createObjectURL(res.data as Blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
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
      qc.setQueryData(queryKeys.sangat(sangatId), data);
      qc.invalidateQueries({ queryKey: queryKeys.sangat(sangatId) });
      qc.invalidateQueries({ queryKey: queryKeys.sangats.all });
      qc.invalidateQueries({ queryKey: queryKeys.familiesAll });
      qc.invalidateQueries({ queryKey: queryKeys.familySuburbsAll });
    },
  });
}

export async function uploadFamilyPhoneTree(
  familyId: string,
  file: File,
): Promise<PhoneTreeFile> {
  const form = new FormData();
  form.append("file", file);
  const { data } = await api.post<PhoneTreeFile>(
    `/api/v1/families/${familyId}/phone-tree`,
    form,
    { headers: { "Content-Type": "multipart/form-data" } },
  );
  return data;
}

export async function deleteFamilyPhoneTree(
  familyId: string,
): Promise<{ deleted: boolean }> {
  const { data } = await api.delete<{ deleted: boolean }>(
    `/api/v1/families/${familyId}/phone-tree`,
  );
  return data;
}

export const FAMILY_PHONE_TREE_ATTACHED = "PHONE_TREE_ATTACHED";

/** Delete an empty household. Members must be moved or removed first.
 *
 * Rejects with 409 and detail PHONE_TREE_ATTACHED when a phone-tree form is
 * still attached, so the caller can warn before passing phoneTreeConfirmed.
 */
export async function deleteFamily(
  familyId: string,
  phoneTreeConfirmed = false,
): Promise<{ deleted: boolean }> {
  const { data } = await api.delete<{ deleted: boolean }>(
    `/api/v1/families/${familyId}`,
    phoneTreeConfirmed ? { params: { phone_tree_confirmed: true } } : undefined,
  );
  return data;
}

/** One household with its members, for the household detail page. */
export function useFamily(familyId: string | null) {
  return useQuery({
    queryKey: ["family", familyId],
    enabled: !!familyId,
    queryFn: async () => {
      const { data } = await api.get<FamilyItem>(
        `/api/v1/families/${familyId}`,
      );
      return data;
    },
  });
}

export type FamilyAddressUpdate = {
  suburb: string;
  state?: string | null;
  comments?: string | null;
};

/** Correct a household's address. The postcode follows the suburb catalogue. */
export async function updateFamilyAddress(
  familyId: string,
  body: FamilyAddressUpdate,
) {
  const { data } = await api.patch(`/api/v1/families/${familyId}`, body);
  return data;
}

export function useUpdateFamilyAddress() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      familyId,
      body,
    }: {
      familyId: string;
      body: FamilyAddressUpdate;
    }) => updateFamilyAddress(familyId, body),
    onSuccess: (_data, variables) => {
      qc.invalidateQueries({ queryKey: ["family", variables.familyId] });
      qc.invalidateQueries({ queryKey: queryKeys.familiesAll });
      qc.invalidateQueries({ queryKey: queryKeys.sangatAll });
    },
  });
}

export function useDeleteFamily() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      familyId,
      phoneTreeConfirmed,
    }: {
      familyId: string;
      phoneTreeConfirmed?: boolean;
    }) => deleteFamily(familyId, phoneTreeConfirmed),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.familiesAll });
    },
  });
}

export function useUploadFamilyPhoneTree(
  familyId: string | null,
  sangatId?: string,
) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => {
      if (!familyId)
        throw new Error("Assign a family before uploading a phone-tree form.");
      return uploadFamilyPhoneTree(familyId, file);
    },
    onSuccess: (data) => {
      if (sangatId) {
        qc.setQueryData(
          queryKeys.sangat(sangatId),
          (current: SangatDetail | undefined) =>
            current ? { ...current, phone_tree: data } : current,
        );
        qc.invalidateQueries({ queryKey: queryKeys.sangat(sangatId) });
      }
      invalidatePhoneTreeCaches(qc, sangatId);
    },
    onError: () => invalidatePhoneTreeCaches(qc, sangatId),
  });
}

export function useDeleteFamilyPhoneTree(
  familyId: string | null,
  sangatId?: string,
) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      if (!familyId) throw new Error("No family is assigned.");
      return deleteFamilyPhoneTree(familyId);
    },
    onSuccess: () => {
      if (sangatId)
        qc.invalidateQueries({ queryKey: queryKeys.sangat(sangatId) });
      invalidatePhoneTreeCaches(qc, sangatId);
    },
    onError: () => invalidatePhoneTreeCaches(qc, sangatId),
  });
}

/** Distinct household suburbs for the centre (Sangat list suburb filter). */
export function useFamilySuburbs(centreId: string | null, allCentres = false) {
  return useQuery({
    queryKey: queryKeys.familySuburbs(centreId),
    enabled: centreScopeEnabled(centreId, allCentres),
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<string[]>("/api/v1/families/suburbs", {
        params: centreScopeParams(centreId),
      });
      if (!Array.isArray(data))
        throw new Error("Invalid family suburbs response");
      return data;
    },
  });
}

export function useFamilies(params: {
  centreId: string | null;
  allCentres?: boolean;
  search?: string;
  limit?: number;
}) {
  const { centreId, allCentres = false, search, limit } = params;
  return useQuery({
    queryKey: queryKeys.families(centreId, search ?? "", limit ?? ""),
    enabled: centreScopeEnabled(centreId, allCentres),
    staleTime: CACHE_POLICY.operational,
    placeholderData: (previous) => previous,
    queryFn: async () => {
      const { data } = await api.get<unknown>("/api/v1/families", {
        params: {
          ...centreScopeParams(centreId),
          ...(search ? { search } : {}),
          ...(limit ? { limit } : {}),
        },
      });
      if (!Array.isArray(data))
        throw new Error("Invalid family lookup response");
      return data as FamilyItem[];
    },
  });
}
