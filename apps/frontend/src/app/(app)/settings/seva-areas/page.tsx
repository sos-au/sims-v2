"use client";

import * as React from "react";
import { feedback } from "@/lib/feedback";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import {
  useCreateSevaArea,
  useEventTypes,
  useSevaAreaAdminTree,
  useUpdateSevaArea,
} from "@/lib/areas-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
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

export default function SevaAreasPage() {
  const { centre, centres, centreId } = useCentre();
  const { canInCentre, isLoading: meLoading } = useCurrentUser();
  const canManage = !!centreId && canInCentre("seva_area.manage", centreId);
  const { data: tree = [], isLoading } = useSevaAreaAdminTree(centreId);
  const { data: eventTypes = [] } = useEventTypes(!!centreId);
  const catalogueOwner =
    centre?.hierarchy_role === "SATELLITE" && centre.parent_centre_id
      ? centres.find((item) => item.id === centre.parent_centre_id)
      : centre;
  const catalogueOwnerName =
    catalogueOwner?.name ??
    (centre?.hierarchy_role === "SATELLITE"
      ? "the parent centre"
      : "the selected centre");
  const catalogueDescription =
    centre?.hierarchy_role === "SATELLITE"
      ? `Using ${catalogueOwnerName}'s catalogue. Categories are managed by the parent centre.`
      : `Parent catalogue for ${catalogueOwnerName}. Satellites use this catalogue directly.`;
  const create = useCreateSevaArea();
  const [name, setName] = React.useState("");
  const [eventTypeId, setEventTypeId] = React.useState("");
  const [createError, setCreateError] = React.useState<string | null>(null);
  const allNodes = React.useMemo(() => {
    const flatten = (nodes: SevaAreaNode[]): SevaAreaNode[] =>
      nodes.flatMap((node) => [node, ...flatten(node.children)]);
    return flatten(tree);
  }, [tree]);
  const sections = React.useMemo(
    () => groupCategoriesByEventType(tree, eventTypes),
    [tree, eventTypes],
  );

  if (meLoading) return null;
  if (!canManage || !centreId) {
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
          Not authorised
        </h1>
        <p className="faint" style={{ marginTop: 6 }}>
          You need catalogue management access for the selected centre.
        </p>
      </div>
    );
  }

  function handleCreateCategory(event: React.FormEvent) {
    event.preventDefault();
    setCreateError(null);
    if (!name.trim() || !eventTypeId || !centreId) {
      setCreateError(
        "Enter a category name and choose an event type, then try again.",
      );
      return;
    }
    create.mutate(
      {
        parent_centre_id: centreId,
        event_type_id: eventTypeId,
        name: name.trim(),
      },
      {
        onSuccess: () => {
          setCreateError(null);
          feedback.success("Category added");
          setName("");
          setEventTypeId("");
        },
        onError: (error: unknown) => {
          const normalized = feedback.errorFrom(error, {
            title: "Could not add category",
            description: "Check the fields and try again.",
          });
          setCreateError(normalized.description);
        },
      },
    );
  }

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">Settings</div>
          <h1 className="title">Seva Areas</h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            {catalogueDescription}
          </p>
        </div>
      </div>
      <form
        onSubmit={handleCreateCategory}
        className="card card-pad task8-catalogue-create"
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
          gap: 12,
          alignItems: "end",
          marginBottom: 18,
        }}
      >
        <label className="task8-field">
          <span>Category name</span>
          <input
            type="text"
            placeholder="e.g. Langar"
            style={{ ...inputStyle, height: 38, width: "100%" }}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <label className="task8-field">
          <span>Event type</span>
          <select
            style={{ ...inputStyle, height: 38, width: "100%" }}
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
        </label>
        <button
          className="btn btn-primary"
          type="submit"
          disabled={create.isPending}
          style={{ height: 38, justifySelf: "start" }}
        >
          {create.isPending ? "Adding…" : "Add category"}
        </button>
      </form>
      {createError && (
        <InlineFeedback
          variant="error"
          title="Could not add category"
          description={createError}
        />
      )}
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
                <SevaAreaNodeRow
                  key={node.id}
                  node={node}
                  ownerId={centreId}
                  allNodes={allNodes}
                />
              ))}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}

function SevaAreaNodeRow({
  node,
  ownerId,
  allNodes,
}: {
  node: SevaAreaNode;
  ownerId: string;
  allNodes: SevaAreaNode[];
}) {
  const [expanded, setExpanded] = React.useState(false);
  const [adding, setAdding] = React.useState(false);
  const [childName, setChildName] = React.useState("");
  const [renaming, setRenaming] = React.useState(false);
  const [nameDraft, setNameDraft] = React.useState(node.name);
  const [actionError, setActionError] = React.useState<string | null>(null);
  const update = useUpdateSevaArea(node.id);
  const create = useCreateSevaArea();
  const hasChildren = node.children.length > 0;
  const canAddChild = node.depth < MAX_DEPTH;
  const isDescendant = (candidate: SevaAreaNode, targetId: string): boolean =>
    candidate.children.some(
      (child) => child.id === targetId || isDescendant(child, targetId),
    );
  const parentOptions = allNodes.filter(
    (candidate) =>
      candidate.id !== node.id &&
      candidate.depth < MAX_DEPTH &&
      candidate.event_type_id === node.event_type_id &&
      !isDescendant(node, candidate.id),
  );
  function saveRename(event: React.FormEvent) {
    event.preventDefault();
    if (!nameDraft.trim() || nameDraft === node.name) return setRenaming(false);
    setActionError(null);
    update.mutate(
      { name: nameDraft.trim() },
      {
        onSuccess: () => {
          feedback.success("Renamed");
          setRenaming(false);
        },
        onError: (error: unknown) => {
          const normalized = feedback.errorFrom(error, {
            title: "Could not rename area",
            description: "Check the name and try again.",
          });
          setActionError(normalized.description);
        },
      },
    );
  }
  function addChild(event: React.FormEvent) {
    event.preventDefault();
    if (!childName.trim()) {
      setActionError("Enter an area name, then try again.");
      return;
    }
    setActionError(null);
    create.mutate(
      { parent_centre_id: ownerId, parent_id: node.id, name: childName.trim() },
      {
        onSuccess: () => {
          setChildName("");
          setAdding(false);
          setExpanded(true);
          feedback.success("Added");
        },
        onError: (error: unknown) => {
          const normalized = feedback.errorFrom(error, {
            title: "Could not add area",
            description: "Check the name and try again.",
          });
          setActionError(normalized.description);
        },
      },
    );
  }
  return (
    <div
      className={`card task8-catalogue-row${node.is_active ? "" : " is-inactive"}`}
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
            >
              <Icon
                name={expanded ? "chevDown" : "chevRight"}
                style={{ width: 14, height: 14 }}
              />
            </button>
          ) : (
            <span style={{ width: 22 }} />
          )}
          {renaming ? (
            <form onSubmit={saveRename}>
              <input
                autoFocus
                style={{ ...inputStyle, width: 200 }}
                value={nameDraft}
                onChange={(e) => setNameDraft(e.target.value)}
              />
              <button className="btn btn-primary btn-sm" type="submit">
                Save
              </button>
            </form>
          ) : (
            <span style={{ fontWeight: node.depth === 0 ? 700 : 600 }}>
              {node.name}
            </span>
          )}
          {!node.is_active && <span className="faint">Inactive</span>}
        </div>
        <div
          className="row task8-catalogue-actions"
          style={{ gap: 6, flexShrink: 0 }}
        >
          <button
            className="btn btn-ghost btn-sm"
            type="button"
            onClick={() => update.mutate({ reorder: "up" })}
            disabled={update.isPending}
            aria-label="Move up"
          >
            ↑
          </button>
          <button
            className="btn btn-ghost btn-sm"
            type="button"
            onClick={() => update.mutate({ reorder: "down" })}
            disabled={update.isPending}
            aria-label="Move down"
          >
            ↓
          </button>
          <select
            aria-label={`Parent for ${node.name}`}
            style={{ ...inputStyle, maxWidth: 180 }}
            value={node.parent_id ?? ""}
            onChange={(event) =>
              update.mutate(
                { parent_id: event.target.value || null },
                {
                  onSuccess: () => setActionError(null),
                  onError: (error: unknown) => {
                    const normalized = feedback.errorFrom(error, {
                      title: "Could not move area",
                      description: "Choose a parent in the same event type.",
                    });
                    setActionError(normalized.description);
                  },
                },
              )
            }
            disabled={update.isPending}
          >
            <option value="">No parent</option>
            {parentOptions.map((candidate) => (
              <option key={candidate.id} value={candidate.id}>
                {candidate.name}
              </option>
            ))}
          </select>
          {canAddChild && (
            <button
              className="btn btn-ghost btn-sm"
              type="button"
              onClick={() => {
                setActionError(null);
                setAdding((v) => !v);
              }}
            >
              <Icon name="plus" style={{ width: 13, height: 13 }} /> Add
            </button>
          )}
          <button
            className="btn btn-ghost btn-sm"
            type="button"
            onClick={() => {
              setActionError(null);
              setRenaming(true);
            }}
          >
            Edit
          </button>
          <button
            className="btn btn-ghost btn-sm"
            type="button"
            onClick={() =>
              update.mutate(
                { is_active: !node.is_active },
                {
                  onSuccess: () => setActionError(null),
                  onError: (error: unknown) => {
                    const normalized = feedback.errorFrom(error, {
                      title: "Could not update area",
                      description: "Deactivate active descendants first.",
                    });
                    setActionError(normalized.description);
                  },
                },
              )
            }
            disabled={update.isPending}
          >
            {node.is_active ? "Deactivate" : "Reactivate"}
          </button>
        </div>
      </div>
      {actionError && (
        <InlineFeedback
          variant="error"
          title="Could not move area"
          description={actionError}
        />
      )}
      {adding && (
        <form
          onSubmit={addChild}
          className="row"
          style={{ gap: 6, marginTop: 8, marginLeft: 30 }}
        >
          <input
            autoFocus
            placeholder="New area name"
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
        <div
          className="col task8-catalogue-children"
          style={{ gap: 6, marginTop: 8, marginLeft: 30 }}
        >
          {node.children.map((child) => (
            <SevaAreaNodeRow
              key={child.id}
              node={child}
              ownerId={ownerId}
              allNodes={allNodes}
            />
          ))}
        </div>
      )}
    </div>
  );
}
