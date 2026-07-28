"use client";

/**
 * Rotation planner data layer — TanStack Query hooks against the live backend.
 *
 * Verified API semantics (2026-06-05):
 *  - GET  /rotation/cycles?centre_id=        -> RotationCycle[]
 *  - GET  /rotation/cycles/{id}              -> RotationCycle
 *  - GET  /rotation/cycles/{id}/proposals    -> RotationProposal[]
 *  - PUT  /rotation/proposals/{id}           -> change action / proposed_seva_area_id
 *  - POST /rotation/proposals/{id}/finalise  -> TOGGLES status DRAFT <-> CONFIRMED
 *  - POST /rotation/proposals/{id}/feedback  -> creates a lead-feedback row
 *  - POST /rotation/cycles/{id}/confirm      -> 400 unless every proposal is CONFIRMED
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  FeedbackUploadResult,
  ProposalUpdate,
  RotationAction,
  RotationCycle,
  RotationProposal,
} from "@/lib/api-types";

export const rotationKeys = {
  cycles: (centreId: string) => ["rotation", "cycles", centreId] as const,
  cycle: (cycleId: string) => ["rotation", "cycle", cycleId] as const,
  proposals: (cycleId: string) => ["rotation", "proposals", cycleId] as const,
};

export function useRotationCycles(centreId: string | null) {
  return useQuery({
    queryKey: rotationKeys.cycles(centreId ?? ""),
    enabled: !!centreId,
    queryFn: async () => {
      const { data } = await api.get<RotationCycle[]>(
        "/api/v1/rotation/cycles",
        {
          params: { centre_id: centreId },
        },
      );
      return data;
    },
  });
}

export function useRotationCycle(cycleId: string | null) {
  return useQuery({
    queryKey: rotationKeys.cycle(cycleId ?? ""),
    enabled: !!cycleId,
    queryFn: async () => {
      const { data } = await api.get<RotationCycle>(
        `/api/v1/rotation/cycles/${cycleId}`,
      );
      return data;
    },
  });
}

export function useProposals(cycleId: string | null) {
  return useQuery({
    queryKey: rotationKeys.proposals(cycleId ?? ""),
    enabled: !!cycleId,
    queryFn: async () => {
      const { data } = await api.get<RotationProposal[]>(
        `/api/v1/rotation/cycles/${cycleId}/proposals`,
      );
      return data;
    },
  });
}

/**
 * Change a proposal's action and/or proposed area. Optimistically patches the
 * proposals cache so the board + summary counts update instantly, like the
 * prototype. Rolls back on error.
 */
export function useUpdateProposal(cycleId: string) {
  const qc = useQueryClient();
  const key = rotationKeys.proposals(cycleId);
  return useMutation({
    mutationFn: async ({ id, body }: { id: string; body: ProposalUpdate }) => {
      const { data } = await api.put<RotationProposal>(
        `/api/v1/rotation/proposals/${id}`,
        body,
      );
      return data;
    },
    onMutate: async ({ id, body }) => {
      await qc.cancelQueries({ queryKey: key });
      const prev = qc.getQueryData<RotationProposal[]>(key);
      qc.setQueryData<RotationProposal[]>(key, (old) =>
        (old ?? []).map((p) => (p.id === id ? applyUpdate(p, body) : p)),
      );
      return { prev };
    },
    onError: (_e, _v, ctx) => {
      if (ctx?.prev) qc.setQueryData(key, ctx.prev);
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: key });
      qc.invalidateQueries({ queryKey: rotationKeys.cycle(cycleId) });
    },
  });
}

/** Toggle a proposal's finalised state (status DRAFT <-> CONFIRMED). */
export function useFinaliseProposal(cycleId: string) {
  const qc = useQueryClient();
  const key = rotationKeys.proposals(cycleId);
  return useMutation({
    mutationFn: async (id: string) => {
      const { data } = await api.post<RotationProposal>(
        `/api/v1/rotation/proposals/${id}/finalise`,
      );
      return data;
    },
    onMutate: async (id) => {
      await qc.cancelQueries({ queryKey: key });
      const prev = qc.getQueryData<RotationProposal[]>(key);
      qc.setQueryData<RotationProposal[]>(key, (old) =>
        (old ?? []).map((p) =>
          p.id === id
            ? { ...p, status: p.status === "CONFIRMED" ? "DRAFT" : "CONFIRMED" }
            : p,
        ),
      );
      return { prev };
    },
    onError: (_e, _v, ctx) => {
      if (ctx?.prev) qc.setQueryData(key, ctx.prev);
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: key });
      qc.invalidateQueries({ queryKey: rotationKeys.cycle(cycleId) });
    },
  });
}

export interface FinaliseAllResult {
  finalised: number;
  message: string;
}

/** Bulk-finalise every DRAFT proposal in the cycle to CONFIRMED in one call. */
export function useFinaliseAllProposals(cycleId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data } = await api.post<FinaliseAllResult>(
        `/api/v1/rotation/cycles/${cycleId}/finalise-all`,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: rotationKeys.proposals(cycleId) });
      qc.invalidateQueries({ queryKey: rotationKeys.cycle(cycleId) });
    },
  });
}

/**
 * Remove a from-waitlist NEW proposal entirely (mistaken or reconsidered bring-in).
 * Backend rejects this for anything that isn't from_waitlist=true — use the action
 * dropdown (DISCONTINUE) for an existing sevadar instead. The waitlist entry itself
 * is untouched; they stay WAITING and can be brought in again later.
 */
export function useRemoveProposal(cycleId: string) {
  const qc = useQueryClient();
  const key = rotationKeys.proposals(cycleId);
  return useMutation({
    mutationFn: async (id: string) => {
      await api.delete(`/api/v1/rotation/proposals/${id}`);
      return id;
    },
    onMutate: async (id) => {
      await qc.cancelQueries({ queryKey: key });
      const prev = qc.getQueryData<RotationProposal[]>(key);
      qc.setQueryData<RotationProposal[]>(key, (old) =>
        (old ?? []).filter((p) => p.id !== id),
      );
      return { prev };
    },
    onError: (_e, _v, ctx) => {
      if (ctx?.prev) qc.setQueryData(key, ctx.prev);
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: key });
      qc.invalidateQueries({ queryKey: rotationKeys.cycle(cycleId) });
    },
  });
}

export interface FeedbackBody {
  member_id: string;
  seva_area_id: string;
  submitted_at: string;
  attendance_rating?: number;
  punctuality_rating?: number;
  follows_instructions_rating?: number;
  responsible_rating?: number;
  team_player_rating?: number;
  takes_initiative_rating?: number;
  wants_to_continue?: boolean;
  can_attend_wednesday?: boolean;
  recommends_action?: RotationAction;
  comment?: string;
}

export function useSubmitFeedback(cycleId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, body }: { id: string; body: FeedbackBody }) => {
      const { data } = await api.post(
        `/api/v1/rotation/proposals/${id}/feedback`,
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: rotationKeys.proposals(cycleId) });
    },
  });
}

/**
 * Download a lead-feedback Excel form for a cycle (whole-cycle when
 * `sevaAreaId` is omitted, otherwise just that sub-area). Fetches the xlsx as a
 * blob via the authed `api` client, parses the filename from
 * Content-Disposition (falling back to `feedback_<area>_<year>.xlsx`), and
 * triggers a browser download.
 */
export async function downloadFeedbackForm(
  cycleId: string,
  sevaAreaId?: string,
  fallbackName?: string,
): Promise<void> {
  const res = await api.get(
    `/api/v1/rotation/cycles/${cycleId}/feedback-form`,
    {
      params: sevaAreaId ? { seva_area_id: sevaAreaId } : undefined,
      responseType: "blob",
    },
  );
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename =
    (match && decodeURIComponent(match[1])) ||
    `feedback_${(fallbackName ?? "cycle").replace(/[^a-z0-9]+/gi, "_")}_${new Date().getFullYear()}.xlsx`;

  const url = window.URL.createObjectURL(res.data as Blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

/**
 * Download the colour-coded "final rotations" workbook for a cycle: Heads &
 * 2ICs, one sheet per area, and a flat searchable master list. Pass `area`
 * (the area's display name, e.g. "Cleaning") to instead get a single-sheet
 * xlsx for just that one area — for sending straight to its coordinator.
 */
export async function downloadFinalRotations(
  cycleId: string,
  area?: string,
  fallbackName?: string,
): Promise<void> {
  const res = await api.get(
    `/api/v1/rotation/cycles/${cycleId}/final-rotations`,
    {
      params: area ? { area } : undefined,
      responseType: "blob",
    },
  );
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const prefix = area ? "final_rotation" : "final_rotations";
  const filename =
    (match && decodeURIComponent(match[1])) ||
    `${prefix}_${(fallbackName ?? area ?? "cycle").replace(/[^a-z0-9]+/gi, "_")}_${new Date().getFullYear()}.xlsx`;

  const url = window.URL.createObjectURL(res.data as Blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

/**
 * Download the combined workbook plus a single-sheet xlsx per area, bundled
 * into one zip — "download everything" as one file instead of N.
 */
export async function downloadFinalRotationsZip(
  cycleId: string,
  areaNames: string[],
  cycleName?: string,
): Promise<void> {
  const res = await api.get(
    `/api/v1/rotation/cycles/${cycleId}/final-rotations/zip`,
    {
      params: new URLSearchParams(areaNames.map((a) => ["areas", a])),
      responseType: "blob",
    },
  );
  const cd: string = res.headers["content-disposition"] ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
  const filename =
    (match && decodeURIComponent(match[1])) ||
    `final_rotations_${(cycleName ?? "cycle").replace(/[^a-z0-9]+/gi, "_")}.zip`;

  const url = window.URL.createObjectURL(res.data as Blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

/**
 * Upload a filled lead-feedback Excel form (multipart, field `file`). On success
 * invalidates the cycle's proposals so imported feedback shows on the board.
 */
export function useUploadFeedback(cycleId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (file: File): Promise<FeedbackUploadResult> => {
      const fd = new FormData();
      fd.append("file", file);
      // Override the client's JSON default so axios sets the multipart boundary.
      const { data } = await api.post<FeedbackUploadResult>(
        `/api/v1/rotation/cycles/${cycleId}/feedback/upload`,
        fd,
        { headers: { "Content-Type": "multipart/form-data" } },
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: rotationKeys.proposals(cycleId) });
      qc.invalidateQueries({ queryKey: rotationKeys.cycle(cycleId) });
    },
  });
}

export function useConfirmCycle(cycleId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data } = await api.post(
        `/api/v1/rotation/cycles/${cycleId}/confirm`,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: rotationKeys.cycle(cycleId) });
      qc.invalidateQueries({ queryKey: rotationKeys.proposals(cycleId) });
    },
  });
}

// ---- Create-rotation flow -------------------------------------------------

export interface RotationCategory {
  id: string;
  name: string;
  code: string;
}

export interface CreateCycleBody {
  centre_id: string;
  category_area_id: string;
  cycle_year: number;
  name?: string | null;
}

/** Depth-0 categories a rotation can be created for (Property / Satsang / …). */
export function useRotationCategories() {
  return useQuery({
    queryKey: ["rotation", "categories"],
    staleTime: 5 * 60 * 1000,
    queryFn: async () => {
      const { data } = await api.get<RotationCategory[]>(
        "/api/v1/rotation/categories",
      );
      return data;
    },
  });
}

export function useCreateCycle() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: CreateCycleBody) => {
      const { data } = await api.post<RotationCycle>(
        "/api/v1/rotation/cycles",
        body,
      );
      return data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["rotation"] }),
  });
}

/** Auto-create KEEP proposals for every active sevadar in the cycle's category. */
export function useGenerateProposals(cycleId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data } = await api.post<{ created: number; message: string }>(
        `/api/v1/rotation/cycles/${cycleId}/generate-proposals`,
      );
      return data;
    },
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: rotationKeys.proposals(cycleId) }),
  });
}

/**
 * Bring waitlist members into a cycle — top N by position (count) or hand-picked
 * (waitlist_entry_ids). `cycleId` is supplied per-call (not fixed at hook-creation
 * time) so this works both from an already-open rotation board (fixed cycle) and
 * from the waitlist page (the target cycle is chosen in a picker at call time).
 */
export function useIntakeWaitlist() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (vars: {
      cycleId: string;
      count?: number;
      waitlist_entry_ids?: string[];
      proposed_seva_area_id?: string;
      proposed_role?: string;
    }) => {
      const { cycleId, ...body } = vars;
      const { data } = await api.post<{ created: number; message: string }>(
        `/api/v1/rotation/cycles/${cycleId}/intake-waitlist`,
        body,
      );
      return data;
    },
    onSuccess: (_data, vars) =>
      qc.invalidateQueries({ queryKey: rotationKeys.proposals(vars.cycleId) }),
  });
}

/** Open a DRAFT cycle for review (DRAFT -> IN_REVIEW). */
export function useStartCycle(cycleId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data } = await api.post<RotationCycle>(
        `/api/v1/rotation/cycles/${cycleId}/start`,
      );
      return data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["rotation"] }),
  });
}

/** Delete a cycle and all its proposals + lead feedback (hard delete). */
export function useDeleteCycle() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (cycleId: string) => {
      await api.delete(`/api/v1/rotation/cycles/${cycleId}`);
      return cycleId;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["rotation"] }),
  });
}

function applyUpdate(
  p: RotationProposal,
  body: ProposalUpdate,
): RotationProposal {
  const next = { ...p };
  if (body.action !== undefined) next.action = body.action;
  if (body.proposed_seva_area_id !== undefined)
    next.proposed_seva_area_id = body.proposed_seva_area_id;
  if (body.proposed_role !== undefined) next.proposed_role = body.proposed_role;
  if (body.comments !== undefined) next.comments = body.comments;
  if (body.discontinuation_reason !== undefined)
    next.discontinuation_reason = body.discontinuation_reason;
  // Discontinue clears the proposed area in the prototype's mental model.
  if (next.action === "DISCONTINUE") {
    next.proposed_area = null;
    next.proposed_seva_area_id = null;
  }
  return next;
}
