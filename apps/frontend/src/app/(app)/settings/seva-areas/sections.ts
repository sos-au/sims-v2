import type { EventTypeOption, SevaAreaNode } from "@/lib/api-types";

export interface EventTypeSection {
  eventTypeId: string;
  label: string;
  categories: SevaAreaNode[];
}

export function groupCategoriesByEventType(
  tree: SevaAreaNode[],
  eventTypes: EventTypeOption[],
): EventTypeSection[] {
  const nameById = new Map(eventTypes.map((et) => [et.id, et.name]));
  const byType = new Map<string, SevaAreaNode[]>();
  for (const node of tree) {
    byType.set(node.event_type_id, [
      ...(byType.get(node.event_type_id) ?? []),
      node,
    ]);
  }
  const sections: EventTypeSection[] = [];
  const seen = new Set<string>();
  for (const et of eventTypes) {
    const categories = byType.get(et.id);
    if (categories?.length) {
      sections.push({ eventTypeId: et.id, label: et.name, categories });
      seen.add(et.id);
    }
  }
  for (const [eventTypeId, categories] of byType) {
    if (!seen.has(eventTypeId) && categories.length) {
      sections.push({
        eventTypeId,
        label: nameById.get(eventTypeId) ?? "Unknown event type",
        categories,
      });
    }
  }
  return sections;
}
