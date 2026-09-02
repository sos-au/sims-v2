"use client";

/**
 * Settings → Seva areas.
 *
 * Admin-managed category > area > sub-area tree — a shared, org-wide taxonomy
 * used identically across every centre. Depth-0 categories are grouped into
 * sections by event type so duplicate names (e.g. two "Administration") stay
 * distinguishable. Gated by `seva_area.manage` (NATIONAL_ADMIN).
 */
import * as React from "react";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  useCreateSevaArea,
  useEventTypes,
  useSevaAreaAdminTree,
  useUpdateSevaArea,
} from "@/lib/areas-api";
import type { EventTypeOption, SevaAreaNode } from "@/lib/api-types";

const inputStyle: React.CSSProperties = {
  height: 32,
  padding: "0 10px",
  borderRadius: 8,
  border: "1px solid var(--line)",
  background: "var(--surface)",
  fontSize: 13,
  color: "var(--ink)",
};

const MAX_DEPTH = 2;

export interface EventTypeSection {
  eventTypeId: string;
  label: string;
  categories: SevaAreaNode[];
}

/** Group depth-0 categories into event-type sections (exported for tests). */
export function groupCategoriesByEventType(
  tree: SevaAreaNode[],
  eventTypes: EventTypeOption[],
): EventTypeSection[] {
  const nameById = new Map(eventTypes.map((et) => [et.id, et.name]));
  const byType = new Map<string, SevaAreaNode[]>();
  for (const node of tree) {
    const list = byType.get(node.event_type_id) ?? [];
    list.push(node);
    byType.set(node.event_type_id, list);
  }

  const sections: EventTypeSection[] = [];
  const seen = new Set<string>();

  // Prefer known event-type catalogue order, then any leftover types.
  for (const et of eventTypes) {
    const categories = byType.get(et.id);
    if (!categories?.length) continue;
    sections.push({
      eventTypeId: et.id,
      label: et.name,
      categories,
    });
    seen.add(et.id);
  }
  for (const [eventTypeId, categories] of byType) {
    if (seen.has(eventTypeId) || categories.length === 0) continue;
    sections.push({
      eventTypeId,
      label: nameById.get(eventTypeId) ?? "Unknown event type",
      categories,
    });
  }
  return sections;
}

export default function SevaAreasPage() {
  const { can, isLoading: meLoading } = useCurrentUser();
  const { data: tree = [], isLoading } = useSevaAreaAdminTree();
  const { data: eventTypes = [] } = useEventTypes();
  const create = useCreateSevaArea();

  const [name, setName] = React.useState("");
  const [eventTypeId, setEventTypeId] = React.useState("");

  const sections = React.useMemo(
    () => groupCategoriesByEventType(tree, eventTypes),
    [tree, eventTypes],
  );

  if (meLoading) return null;

  if (!can("seva_area.manage")) {
    return (
      <div
        className="card card-pad"
        style={{ maxWidth: 520, margin: "40px auto", textAlign: "center" }}
      >
        <Icon
          name="settings"
          style={{ width: 28, height: 28, color: "var(--ink-faint)" }}
        />
        <h1 style={{ fontSize: 18, fontWeight: 800, marginTop: 10 }}>
          Not authorized
        </h1>
        <p className="faint" style={{ marginTop: 6 }}>
          You need the <code>seva_area.manage</code> permission to manage seva
          areas.
        </p>
      </div>
    );
  }

  function handleCreateCategory(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim() || !eventTypeId) return;
    create.mutate(
      { event_type_id: eventTypeId, name: name.trim() },
      {
        onSuccess: () => {
          toast.success("Category added");
          setName("");
          setEventTypeId("");
        },
        onError: (err: unknown) => {
          const detail = (err as { response?: { data?: { detail?: string } } })
            ?.response?.data?.detail;
          toast.error(detail || "Could not add category");
        },
      },
    );
  }

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">Settings</div>
          <h1 className="title">Seva areas</h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            The shared category → area → sub-area taxonomy, grouped by event
            type
          </p>
        </div>
      </div>

      <form
        onSubmit={handleCreateCategory}
        className="card card-pad"
        style={{ marginBottom: 18 }}
      >
        <div
          className="row"
          style={{ gap: 10, flexWrap: "wrap", alignItems: "center" }}
        >
          <input
            type="text"
            placeholder="e.g. Langar"
            style={{ ...inputStyle, width: 220 }}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <select
            style={inputStyle}
            value={eventTypeId}
            onChange={(e) => setEventTypeId(e.target.value)}
          >
            <option value="">Event type…</option>
            {eventTypes.map((et) => (
              <option key={et.id} value={et.id}>
                {et.name}
              </option>
            ))}
          </select>
          <button
            className="btn btn-primary"
            type="submit"
            disabled={create.isPending}
          >
            {create.isPending ? "Adding…" : "Add category"}
          </button>
        </div>
      </form>

      {isLoading && <p className="faint">Loading…</p>}
      {!isLoading && tree.length === 0 && (
        <p className="faint">No categories yet.</p>
      )}

      <div className="col" style={{ gap: 22 }}>
        {sections.map((section) => (
          <section
            key={section.eventTypeId}
            aria-labelledby={`et-${section.eventTypeId}`}
          >
            <h2
              id={`et-${section.eventTypeId}`}
              className="sec"
              style={{ fontSize: 13, marginBottom: 10 }}
            >
              {section.label}
            </h2>
            <div className="col" style={{ gap: 8 }}>
              {section.categories.map((node) => (
                <SevaAreaNodeRow key={node.id} node={node} />
              ))}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}

function SevaAreaNodeRow({ node }: { node: SevaAreaNode }) {
  const [expanded, setExpanded] = React.useState(false);
  const [adding, setAdding] = React.useState(false);
  const [childName, setChildName] = React.useState("");
  const [renaming, setRenaming] = React.useState(false);
  const [nameDraft, setNameDraft] = React.useState(node.name);

  const update = useUpdateSevaArea(node.id);
  const create = useCreateSevaArea();

  const hasChildren = node.children.length > 0;
  const canAddChild = node.depth < MAX_DEPTH;

  function toggleActive() {
    update.mutate(
      { is_active: !node.is_active },
      {
        onSuccess: () =>
          toast.success(node.is_active ? "Deactivated" : "Reactivated"),
        onError: () => toast.error("Could not update"),
      },
    );
  }

  function saveRename(e: React.FormEvent) {
    e.preventDefault();
    if (!nameDraft.trim() || nameDraft === node.name) {
      setRenaming(false);
      return;
    }
    update.mutate(
      { name: nameDraft.trim() },
      {
        onSuccess: () => {
          toast.success("Renamed");
          setRenaming(false);
        },
        onError: () => toast.error("Could not rename"),
      },
    );
  }

  function handleAddChild(e: React.FormEvent) {
    e.preventDefault();
    if (!childName.trim()) return;
    create.mutate(
      { parent_id: node.id, name: childName.trim() },
      {
        onSuccess: () => {
          toast.success("Added");
          setChildName("");
          setAdding(false);
          setExpanded(true);
        },
        onError: (err: unknown) => {
          const detail = (err as { response?: { data?: { detail?: string } } })
            ?.response?.data?.detail;
          toast.error(detail || "Could not add");
        },
      },
    );
  }

  const childLabel = node.depth === 0 ? "area" : "sub-area";

  return (
    <div
      className="card"
      style={{ padding: "10px 14px", opacity: node.is_active ? 1 : 0.55 }}
    >
      <div
        className="row"
        style={{
          gap: 8,
          alignItems: "center",
          justifyContent: "space-between",
        }}
      >
        <div
          className="row"
          style={{ gap: 8, alignItems: "center", minWidth: 0, flex: 1 }}
        >
          {hasChildren ? (
            <button
              className="btn btn-ghost btn-sm"
              onClick={() => setExpanded((v) => !v)}
              aria-label={expanded ? "Collapse" : "Expand"}
              style={{ padding: 4 }}
            >
              <Icon
                name={expanded ? "chevDown" : "chevRight"}
                style={{ width: 14, height: 14 }}
              />
            </button>
          ) : (
            <span style={{ width: 22, display: "inline-block" }} />
          )}

          {renaming ? (
            <form onSubmit={saveRename} className="row" style={{ gap: 6 }}>
              <input
                autoFocus
                style={{ ...inputStyle, width: 200 }}
                value={nameDraft}
                onChange={(e) => setNameDraft(e.target.value)}
                onBlur={saveRename}
              />
            </form>
          ) : (
            <span
              style={{
                fontWeight: node.depth === 0 ? 700 : 600,
                fontSize: node.depth === 0 ? 14 : 13,
              }}
              onDoubleClick={() => setRenaming(true)}
            >
              {node.name}
            </span>
          )}
        </div>

        <div className="row" style={{ gap: 6, flexShrink: 0 }}>
          {canAddChild && (
            <button
              className="btn btn-ghost btn-sm"
              onClick={() => setAdding((v) => !v)}
            >
              <Icon name="plus" style={{ width: 13, height: 13 }} />{" "}
              {childLabel}
            </button>
          )}
          <button
            className="btn btn-ghost btn-sm"
            onClick={() => setRenaming(true)}
          >
            <Icon name="edit" style={{ width: 13, height: 13 }} />
          </button>
          <button
            className="btn btn-ghost btn-sm"
            onClick={toggleActive}
            disabled={update.isPending}
          >
            {node.is_active ? "Deactivate" : "Reactivate"}
          </button>
        </div>
      </div>

      {adding && (
        <form
          onSubmit={handleAddChild}
          className="row"
          style={{ gap: 6, marginTop: 8, marginLeft: 30 }}
        >
          <input
            autoFocus
            placeholder={`New ${childLabel} name`}
            style={{ ...inputStyle, width: 220 }}
            value={childName}
            onChange={(e) => setChildName(e.target.value)}
          />
          <button
            className="btn btn-primary btn-sm"
            type="submit"
            disabled={create.isPending}
          >
            Add
          </button>
        </form>
      )}

      {expanded && hasChildren && (
        <div className="col" style={{ gap: 6, marginTop: 8, marginLeft: 30 }}>
          {node.children.map((child) => (
            <SevaAreaNodeRow key={child.id} node={child} />
          ))}
        </div>
      )}
    </div>
  );
}
