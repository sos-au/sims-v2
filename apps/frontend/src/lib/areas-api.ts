"use client";

/**
 * Seva-area tree hook. GET /seva-areas?category=Satsang returns the Satsang
 * root node with `.children` = the areas (used for the filter chips and the
 * generate-forms modal). We flatten to the depth-1 area names.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  SevaAreaCreateBody,
  EventTypeOption,
  SevaAreaNode,
  SevaAreaUpdateBody,
} from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

export function useSevaAreaTree(
  category = "Satsang",
  eventType?: string,
  centreId?: string | null,
) {
  return useQuery({
    queryKey: [
      ...queryKeys.areas.tree(category, eventType ?? ""),
      centreId ?? "",
    ],
    enabled: !!centreId,
    staleTime: CACHE_POLICY.reference,
    queryFn: async () => {
      const { data } = await api.get<SevaAreaNode[]>("/api/v1/seva-areas", {
        params: {
          category,
          centre_id: centreId,
          ...(eventType ? { event_type: eventType } : {}),
        },
      });
      return data;
    },
  });
}

// Dropped from the filter chip row entirely (not from the data — people in
// these areas still show up under "All areas").
const HIDDEN_AREAS = new Set(["Kitchen/Tea", "Hall Set Up"]);

/**
 * Depth-1 area names under the category root (e.g. "Audio Visual(AV)"), except
 * "Ushering/Crowd Control" which expands into its real sub-areas (Outside
 * Ushering, Inside Ushering, Wheel Chairs) so the filter chips distinguish
 * them instead of lumping everyone under one combined button. The generic
 * "Ushering" leaf under it is unused/empty and is dropped from the list.
 */
export function useAreaNames(
  category = "Satsang",
  centreId?: string | null,
): string[] {
  const { data } = useSevaAreaTree(category, undefined, centreId);
  const root = data?.[0];
  const areas = (root?.children ?? []).filter((a) => !HIDDEN_AREAS.has(a.name));
  return areas.flatMap((a) =>
    a.name === "Ushering/Crowd Control"
      ? a.children.filter((c) => c.name !== "Ushering").map((c) => c.name)
      : [a.name],
  );
}

export interface AreaOption {
  id: string;
  name: string;
}

/** Collect the leaf (no-children) nodes of a tree as flat {id, name} options. */
export function leafOptions(
  nodes: SevaAreaNode[],
  parentName?: string,
): AreaOption[] {
  const out: AreaOption[] = [];
  for (const n of nodes) {
    if (n.children && n.children.length > 0) {
      out.push(...leafOptions(n.children, n.name));
    } else {
      // A leaf whose own name repeats its parent (one-child areas) reads cleanly
      // on its own; otherwise prefix the parent area for context.
      const label =
        parentName && parentName !== n.name
          ? `${parentName} · ${n.name}`
          : n.name;
      out.push({ id: n.id, name: label });
    }
  }
  return out;
}

/**
 * Flattened leaf seva-areas under a category, as {id, name} — the rotate-to
 * picker options. Leaf ids are the `proposed_seva_area_id` values the API
 * expects. Sorted by display name.
 */
export function useSevaAreaOptions(
  category = "Satsang",
  centreId?: string | null,
): AreaOption[] {
  const { data } = useSevaAreaTree(category, undefined, centreId);
  const root = data?.[0];
  if (!root) return [];
  return leafOptions(root.children ?? []).sort((a, b) =>
    a.name.localeCompare(b.name),
  );
}

/**
 * Full seva-area tree (ALL categories) for the dependent picker in the seva
 * dialog. The picker walks category -> area -> sub-area (leaf) and excludes
 * admin noise.
 */
export function useSevaAreaFullTree(
  eventType?: string,
  centreId?: string | null,
) {
  return useQuery({
    queryKey: [
      ...queryKeys.areas.full(eventType ?? ""),
      centreId === undefined ? "" : centreId,
    ],
    enabled: centreId === undefined || !!centreId,
    staleTime: CACHE_POLICY.reference,
    queryFn: async () => {
      const { data } = await api.get<SevaAreaNode[]>("/api/v1/seva-areas", {
        params: {
          ...(centreId ? { centre_id: centreId } : {}),
          ...(eventType ? { event_type: eventType } : {}),
        },
      });
      return data;
    },
  });
}

export interface AreaGroup {
  category: string;
  areas: AreaOption[];
}
/** All leaf seva-areas grouped by category — for a grouped seva-area filter. */
export function useSevaAreaGroups(centreId?: string | null): AreaGroup[] {
  const { data } = useSevaAreaFullTree(undefined, centreId);
  if (!data) return [];
  // The tree can contain duplicate depth-0 roots (e.g. two "Administration");
  // merge same-named categories so each optgroup key stays unique.
  const byCat = new Map<string, AreaOption[]>();
  for (const cat of data) {
    byCat.set(cat.name, [
      ...(byCat.get(cat.name) ?? []),
      ...leafOptions(cat.children ?? []),
    ]);
  }
  return Array.from(byCat, ([category, areas]) => ({
    category,
    // Dedupe leaves by id, then sort by display name.
    areas: Array.from(new Map(areas.map((a) => [a.id, a])).values()).sort(
      (a, b) => a.name.localeCompare(b.name),
    ),
  }))
    .filter((g) => g.areas.length > 0)
    .sort((a, b) => a.category.localeCompare(b.category));
}

// ---------------------------------------------------------------------------
// Admin management (Settings → Seva areas) — create/edit/deactivate nodes.
// Catalogues belong to the selected parent centre and are scoped by permission.
// ---------------------------------------------------------------------------

/** Full tree for the selected centre's parent catalogue, including inactive nodes. */
export function useSevaAreaAdminTree(centreId?: string | null) {
  return useQuery({
    queryKey: [...queryKeys.areas.admin, centreId ?? ""],
    enabled: !!centreId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<SevaAreaNode[]>("/api/v1/seva-areas", {
        params: { centre_id: centreId, include_inactive: true },
      });
      return data;
    },
  });
}

/** The (small, fixed) set of event types, for the new-category picker. */
export function useEventTypes(enabled = true) {
  return useQuery({
    queryKey: queryKeys.areas.eventTypes,
    enabled,
    staleTime: CACHE_POLICY.staticReference,
    queryFn: async () => {
      const { data } = await api.get<EventTypeOption[]>(
        "/api/v1/seva-areas/event-types",
      );
      return data;
    },
  });
}

export interface ScopedSevaAreaCreateBody extends SevaAreaCreateBody {
  parent_centre_id: string;
  sort_order?: number;
}

export interface ScopedSevaAreaUpdateBody extends SevaAreaUpdateBody {
  parent_id?: string | null;
  sort_order?: number;
  reorder?: "up" | "down";
}

export function useCreateSevaArea() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: ScopedSevaAreaCreateBody) => {
      const { data } = await api.post<SevaAreaNode>("/api/v1/seva-areas", body);
      return data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.areas.all }),
  });
}

export function useUpdateSevaArea(areaId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: ScopedSevaAreaUpdateBody) => {
      const { data } = await api.patch<SevaAreaNode>(
        `/api/v1/seva-areas/${areaId}`,
        body,
      );
      return data;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.areas.all }),
  });
}
