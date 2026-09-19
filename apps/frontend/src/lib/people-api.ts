"use client";

/**
 * People data layer — sevadars + waitlist hooks against the live backend.
 *  - GET /sevadars?centre_id=&category=&search=  -> { total, items: Sevadar[] }
 *  - GET /waitlist?centre_id=                     -> WaitlistEntry[]
 */
import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import api from "@/lib/api";
import { useCentre } from "@/components/centre-context";
import type {
  CatalogItem,
  LanguageCatalogItem,
  SevadarDetail,
  SevadarListResponse,
  SevadarUpdate,
  WaitlistListResponse,
} from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";
import { registerSevadar } from "@/lib/sevadar-registration-api";

export type {
  CatalogItem,
  LanguageCatalogItem,
  SevadarRegister,
  SevadarUpdate,
} from "@/lib/api-types";

function preserveIssuedQrToken(
  data: SevadarDetail,
  cached: SevadarDetail | undefined,
): SevadarDetail {
  if (
    !data.qr_code &&
    data.qr_credential_id &&
    cached?.qr_code &&
    cached.qr_credential_id === data.qr_credential_id
  ) {
    return { ...data, qr_code: cached.qr_code };
  }
  return data;
}

function qrTokenKey(sevadarId: string, credentialId: string) {
  return queryKeys.sevadarQrToken(sevadarId, credentialId);
}

function invalidateSevadarPhotoCaches(
  qc: QueryClient,
  sevadarId: string,
  sangatId?: string,
) {
  if (sangatId) qc.invalidateQueries({ queryKey: queryKeys.sangat(sangatId) });
  qc.invalidateQueries({ queryKey: queryKeys.sangatAll });
  qc.invalidateQueries({ queryKey: queryKeys.sangats.all });
  qc.invalidateQueries({ queryKey: queryKeys.sevadarAll });
  qc.invalidateQueries({ queryKey: queryKeys.sevadars.all });
  qc.invalidateQueries({ queryKey: queryKeys.waitlist.all });
  qc.invalidateQueries({ queryKey: queryKeys.waitlist.entriesAll });
  qc.invalidateQueries({ queryKey: queryKeys.rotation.all });
  qc.invalidateQueries({ queryKey: queryKeys.seva(sevadarId) });
  qc.invalidateQueries({ queryKey: queryKeys.idCards.all });
  qc.invalidateQueries({ queryKey: queryKeys.idCards.detailAll });
  qc.invalidateQueries({ queryKey: queryKeys.idCards.printCandidatesAll });
}

function mergeSevadarPhotoResponse(
  data: SevadarDetail,
  cached: SevadarDetail | undefined,
): SevadarDetail {
  return cached ? { ...cached, photo_url: data.photo_url } : data;
}

/** A catalog entry — used for languages and certificate types. */
export function useRegisterSevadar() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: registerSevadar,
    onSuccess: (data) => {
      qc.setQueryData(queryKeys.sevadar(data.id), data);
      qc.invalidateQueries({ queryKey: queryKeys.sevadars.all });
      qc.invalidateQueries({ queryKey: queryKeys.sangats.all });
      qc.invalidateQueries({ queryKey: queryKeys.sangat(data.sangat_id) });
      qc.invalidateQueries({ queryKey: queryKeys.waitlist.all });
      qc.invalidateQueries({ queryKey: queryKeys.waitlist.entriesAll });
      qc.invalidateQueries({ queryKey: queryKeys.idCards.printCandidatesAll });
    },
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
      qc.setQueryData(
        queryKeys.sevadar(sevadarId),
        preserveIssuedQrToken(
          data,
          qc.getQueryData<SevadarDetail>(queryKeys.sevadar(sevadarId)),
        ),
      );
      qc.invalidateQueries({ queryKey: queryKeys.sevadars.all });
      qc.invalidateQueries({ queryKey: queryKeys.waitlist.all });
      qc.invalidateQueries({ queryKey: queryKeys.waitlist.entriesAll });
      qc.invalidateQueries({ queryKey: queryKeys.idCards.printCandidatesAll });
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
    onSuccess: (data) => {
      const previous = qc.getQueryData<SevadarDetail>(
        queryKeys.sevadar(sevadarId),
      );
      if (previous?.qr_code && previous.qr_credential_id) {
        qc.setQueryData(
          qrTokenKey(sevadarId, previous.qr_credential_id),
          previous.qr_code,
        );
      }
      qc.setQueryData(queryKeys.sevadar(sevadarId), data);
      qc.invalidateQueries({ queryKey: queryKeys.sevadars.all });
      qc.invalidateQueries({ queryKey: queryKeys.idCards.printCandidatesAll });
    },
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
    onSuccess: (data) => {
      const restoredToken = data.qr_credential_id
        ? qc.getQueryData<string>(qrTokenKey(sevadarId, data.qr_credential_id))
        : undefined;
      qc.setQueryData(
        queryKeys.sevadar(sevadarId),
        restoredToken ? { ...data, qr_code: restoredToken } : data,
      );
      qc.invalidateQueries({ queryKey: queryKeys.sevadars.all });
      qc.invalidateQueries({ queryKey: queryKeys.idCards.printCandidatesAll });
    },
  });
}

/** Upload/replace a Sevadar profile photo. Pass SEVADAR id. */
export async function uploadSevadarPhoto(
  sevadarId: string,
  selection: {
    file: File;
    x: number;
    y: number;
    width: number;
    height: number;
  },
) {
  const fd = new FormData();
  fd.append("file", selection.file);
  fd.append("x", String(selection.x));
  fd.append("y", String(selection.y));
  fd.append("width", String(selection.width));
  fd.append("height", String(selection.height));
  const { data } = await api.post<SevadarDetail>(
    `/api/v1/sevadars/${sevadarId}/photo`,
    fd,
    { headers: { "Content-Type": "multipart/form-data" } },
  );
  return data;
}

export function useUploadSevadarPhoto(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (selection: {
      file: File;
      x: number;
      y: number;
      width: number;
      height: number;
    }) => uploadSevadarPhoto(sevadarId, selection),
    onSuccess: (data) => {
      const cached = qc.getQueryData<SevadarDetail>(
        queryKeys.sevadar(sevadarId),
      );
      qc.setQueryData(
        queryKeys.sevadar(sevadarId),
        mergeSevadarPhotoResponse(data, cached),
      );
      invalidateSevadarPhotoCaches(qc, sevadarId, data.sangat_id);
    },
    onError: () => {
      const cached = qc.getQueryData<SevadarDetail>(
        queryKeys.sevadar(sevadarId),
      );
      invalidateSevadarPhotoCaches(qc, sevadarId, cached?.sangat_id);
    },
  });
}

/** Remove a Sevadar profile photo. Pass SEVADAR id. */
export function useDeleteSevadarPhoto(sevadarId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data } = await api.delete<SevadarDetail>(
        `/api/v1/sevadars/${sevadarId}/photo`,
      );
      return data;
    },
    onSuccess: (data) => {
      const cached = qc.getQueryData<SevadarDetail>(
        queryKeys.sevadar(sevadarId),
      );
      qc.setQueryData(
        queryKeys.sevadar(sevadarId),
        mergeSevadarPhotoResponse(data, cached),
      );
      invalidateSevadarPhotoCaches(qc, sevadarId, data.sangat_id);
    },
    onError: () => {
      const cached = qc.getQueryData<SevadarDetail>(
        queryKeys.sevadar(sevadarId),
      );
      invalidateSevadarPhotoCaches(qc, sevadarId, cached?.sangat_id);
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
  sevaAreaId?: string;
  minAge?: number;
  maxAge?: number;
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
    sevaAreaId,
    minAge,
    maxAge,
    offset = 0,
    limit = 50,
  } = params;
  return useQuery({
    queryKey: queryKeys.sevadars.list(
      centreId,
      category ?? "",
      search ?? "",
      status ?? "",
      gender ?? "",
      initiated ?? "",
      sevaAreaId ?? "",
      minAge ?? "",
      maxAge ?? "",
      offset,
      limit,
    ),
    enabled: !!centreId,
    staleTime: CACHE_POLICY.operational,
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
          ...(sevaAreaId ? { seva_area_id: sevaAreaId } : {}),
          ...(minAge != null ? { min_age: minAge } : {}),
          ...(maxAge != null ? { max_age: maxAge } : {}),
          offset,
          limit,
        },
      });
      return data;
    },
  });
}

/**
 * All sevadars in a centre, for callers building an id → field lookup map
 * (e.g. current seva area, status) rather than rendering a paged list.
 * /api/v1/sevadars caps `limit` at 200 per page, so this loops pages until
 * exhausted instead of requesting one oversized page — a single request
 * above 200 gets rejected outright (422), and even a same-size request
 * would silently miss anyone past the cap for a centre with more sevadars
 * than that.
 */
export function useAllSevadars(centreId: string | null, enabled = true) {
  const PAGE = 200;
  return useQuery({
    queryKey: [...queryKeys.sevadars.all, "full", centreId],
    enabled: enabled && !!centreId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const items: SevadarListResponse["items"] = [];
      let offset = 0;
      for (;;) {
        const { data } = await api.get<SevadarListResponse>(
          "/api/v1/sevadars",
          {
            params: { centre_id: centreId, limit: PAGE, offset },
          },
        );
        items.push(...data.items);
        offset += PAGE;
        if (data.items.length < PAGE || offset >= data.total) break;
      }
      return items;
    },
  });
}

/** Fetch one sevadar by ID — enriched, NOT centre-scoped, so a profile always loads. */
export function useSevadar(sevadarId: string | undefined) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: queryKeys.sevadar(sevadarId),
    enabled: !!sevadarId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<SevadarDetail>(
        `/api/v1/sevadars/${sevadarId}`,
      );
      return preserveIssuedQrToken(
        data,
        qc.getQueryData<SevadarDetail>(["sevadar", sevadarId]),
      );
    },
  });
}

/** All languages, for the edit-form language picker. Returns [{id, code, name}]. */
export function useLanguageCatalog() {
  return useQuery({
    queryKey: queryKeys.languageCatalog,
    staleTime: CACHE_POLICY.reference,
    queryFn: async () => {
      const { data } = await api.get<LanguageCatalogItem[]>(
        "/api/v1/sevadars/language-catalog",
      );
      return data;
    },
  });
}

/** A centre's certificate types, for the edit-form certificate picker. Returns [{id, name}]. */
export function useCertTypeCatalog(centreId: string | null | undefined) {
  return useQuery({
    queryKey: queryKeys.certTypeCatalog(centreId),
    enabled: !!centreId,
    staleTime: CACHE_POLICY.reference,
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
    queryKey: queryKeys.waitlist.list(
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
    ),
    enabled: !!centreId,
    staleTime: CACHE_POLICY.operational,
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

/** Download waitlist entries matching the current list filters (Spec 10 EXP-04). */
export async function downloadWaitlistListCsv(params: {
  centreId?: string | null;
  search?: string;
  status?: string;
  wednesdayAvailable?: boolean | null;
  isAvailable?: boolean | null;
  transportMode?: string;
  assignedCallerId?: string;
  year?: number;
  birthYear?: number;
}): Promise<void> {
  const res = await api.get("/api/v1/waitlist/export", {
    params: {
      centre_id: params.centreId || undefined,
      ...(params.search ? { search: params.search } : {}),
      ...(params.status ? { status: params.status } : {}),
      ...(params.wednesdayAvailable != null
        ? { wednesday_available: params.wednesdayAvailable }
        : {}),
      ...(params.isAvailable != null
        ? { is_available: params.isAvailable }
        : {}),
      ...(params.transportMode ? { transport_mode: params.transportMode } : {}),
      ...(params.assignedCallerId
        ? { assigned_caller_id: params.assignedCallerId }
        : {}),
      ...(params.year ? { year: params.year } : {}),
      ...(params.birthYear ? { birth_year: params.birthYear } : {}),
    },
    responseType: "blob",
  });
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename =
    (match && decodeURIComponent(match[1])) || "waitlist_list.csv";
  const url = window.URL.createObjectURL(res.data as Blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

/** Download sevadars matching the current list filters (Spec 10 EXP-01). */
export async function downloadSevadarListCsv(params: {
  centreId?: string | null;
  category?: string;
  status?: string;
  gender?: string;
  initiated?: boolean | null;
  sevaAreaId?: string;
  minAge?: number;
  maxAge?: number;
  search?: string;
}): Promise<void> {
  const res = await api.get("/api/v1/sevadars/export", {
    params: {
      centre_id: params.centreId || undefined,
      category:
        params.category && params.category !== "All"
          ? params.category
          : undefined,
      status:
        params.status && params.status !== "All" ? params.status : undefined,
      gender: params.gender || undefined,
      initiated:
        params.initiated === null || params.initiated === undefined
          ? undefined
          : params.initiated,
      seva_area_id: params.sevaAreaId || undefined,
      ...(params.minAge != null ? { min_age: params.minAge } : {}),
      ...(params.maxAge != null ? { max_age: params.maxAge } : {}),
      search: params.search || undefined,
    },
    responseType: "blob",
  });
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename =
    (match && decodeURIComponent(match[1])) || "sevadar_list.csv";
  const url = window.URL.createObjectURL(res.data as Blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

function downloadBlob(
  response: { data: Blob; headers: Record<string, string> },
  fallback: string,
) {
  const cd = response.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename = (match && decodeURIComponent(match[1])) || fallback;
  const url = window.URL.createObjectURL(response.data);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.URL.revokeObjectURL(url);
}

/** Download a server-validated selected Sevadar CSV (Plan 30). */
export async function downloadSelectedSevadarCsv(
  centreId: string,
  ids: string[],
): Promise<void> {
  const response = await api.post<Blob>(
    "/api/v1/sevadars/bulk/export",
    { centre_id: centreId, ids },
    { responseType: "blob" },
  );
  downloadBlob(
    {
      data: response.data,
      headers: response.headers as Record<string, string>,
    },
    "sevadar_selected.csv",
  );
}

/** Download a bounded selected profile archive (Plan 30). */
export async function downloadSelectedProfileArchive(
  centreId: string,
  ids: string[],
): Promise<void> {
  const response = await api.post<Blob>(
    "/api/v1/sevadars/bulk/profile-export",
    { centre_id: centreId, ids },
    { responseType: "blob" },
  );
  downloadBlob(
    {
      data: response.data,
      headers: response.headers as Record<string, string>,
    },
    "sevadar_profiles.zip",
  );
}

export type IdCardPreflight = {
  centre_id: string;
  requested_count: number;
  eligible_ids: string[];
  excluded: Array<{ id: string; reason: string }>;
  warnings: Record<string, string[]>;
  selection_revision: string;
  handoff_url: string;
};

/** Run server-side ID-card eligibility before opening existing print workflow. */
export async function preflightSelectedIdCards(
  centreId: string,
  ids: string[],
): Promise<IdCardPreflight> {
  const { data } = await api.post<IdCardPreflight>(
    "/api/v1/sevadars/bulk/id-card-preflight",
    { centre_id: centreId, ids },
  );
  return data;
}

/** Download server-generated sevadar profile PDF (Spec 10 RPT-07). */
export async function downloadSevadarProfilePdf(
  sevadarId: string,
): Promise<void> {
  const res = await api.get(`/api/v1/sevadars/${sevadarId}/profile/export`, {
    responseType: "blob",
  });
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename =
    (match && decodeURIComponent(match[1])) || "sevadar_profile.pdf";
  const url = window.URL.createObjectURL(res.data as Blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

/** Download seva assignments matching filters (Spec 10 EXP-05). */
export async function downloadSevaAssignmentListCsv(params: {
  centreId?: string | null;
  category?: string;
  status?: string;
  role?: string;
  sevaAreaId?: string;
  eventId?: string;
  search?: string;
}): Promise<void> {
  const res = await api.get("/api/v1/seva/export", {
    params: {
      centre_id: params.centreId || undefined,
      category:
        params.category && params.category !== "All"
          ? params.category
          : undefined,
      status:
        params.status && params.status !== "All" ? params.status : undefined,
      role: params.role || undefined,
      seva_area_id: params.sevaAreaId || undefined,
      event_id: params.eventId || undefined,
      search: params.search || undefined,
    },
    responseType: "blob",
  });
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename =
    (match && decodeURIComponent(match[1])) || "seva_assignment_list.csv";
  const url = window.URL.createObjectURL(res.data as Blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}
