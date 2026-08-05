"use client";

/** Shared seva-area leaf flattening for allocation + demand UIs (Decision 030). */
import type { CSSProperties } from "react";
import type { SevaAreaNode } from "@/lib/api-types";

export type LeafOption = {
  id: string;
  label: string;
  leafName: string;
  categoryId: string | null;
  categoryName: string | null;
  areaId: string | null;
  areaName: string | null;
  eventTypeId: string | null;
  depth: number;
};

export function flattenLeaves(
  nodes: SevaAreaNode[],
  parent?: SevaAreaNode,
  grand?: SevaAreaNode,
): LeafOption[] {
  const out: LeafOption[] = [];
  for (const n of nodes) {
    if (n.children?.length) {
      out.push(...flattenLeaves(n.children, n, parent));
    } else if (n.depth >= 1) {
      const categoryId =
        n.depth === 0
          ? n.id
          : parent?.depth === 0
            ? parent.id
            : (grand?.id ?? null);
      const categoryName =
        n.depth === 0
          ? n.name
          : parent?.depth === 0
            ? parent.name
            : (grand?.name ?? null);
      const areaId =
        n.depth === 1 ? n.id : parent?.depth === 1 ? parent.id : null;
      const areaName =
        n.depth === 1 ? n.name : parent?.depth === 1 ? parent.name : null;
      // Decision 030: collapse same-named area/leaf to one label in pickers.
      const label = [grand?.name, parent?.name, n.name]
        .filter(Boolean)
        .filter((v, i, a) => a.indexOf(v) === i)
        .join(" · ");
      out.push({
        id: n.id,
        label,
        leafName: n.name,
        categoryId,
        categoryName,
        areaId,
        areaName,
        eventTypeId: n.event_type_id,
        depth: n.depth,
      });
    }
  }
  return out;
}

export function statusTone(status: string): CSSProperties {
  if (status === "Met") return { color: "var(--ok, #1a7f37)" };
  if (status.startsWith("Over")) return { color: "var(--warn, #9a6700)" };
  if (status.startsWith("Short")) return { color: "var(--danger, #cf222e)" };
  return {};
}
