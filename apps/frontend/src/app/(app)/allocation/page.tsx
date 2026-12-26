"use client";

/**
 * Allocation — seva demand planning (Spec 06 / Decision 029) with the
 * allocation-gap read-through (Spec 10) inlined per row, matching the design's
 * single combined screen. The read-only, export-friendly breakdown with KPI
 * tiles still lives at /reports/allocation; this page is the operational one
 * (create/edit/soft-delete demand), just enriched with each row's reported
 * Allocated/Variance/Status from the same report data source.
 */
import {
  ActionButton as SimsActionButton,
  FormSurface as SimsFormSurface,
  RecordsTable as SimsRecordsTable,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { feedback } from "@/lib/feedback";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";
import { normalizeApiError } from "@/lib/api-error";
import { Can } from "@/components/can";
import { AllocatedCount } from "@/components/allocation/allocated-count";
import { AllocatedPeople } from "@/components/allocation/allocated-people";
import { Icon } from "@/components/icon";
import { Badge, Field, inputStyle } from "@/components/primitives";
import type { BadgeKind } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { centreScopeEnabled } from "@/lib/centre-scope";
import { useSevaAreaFullTree } from "@/lib/areas-api";
import {
  useAllocationReport,
  useCreateSevaDemand,
  useReportEvents,
  useSevaDemandList,
  useSoftDeleteSevaDemand,
  useUpdateSevaDemand,
  type SevaDemandRow,
} from "@/lib/allocation-api";
import { flattenLeaves } from "@/lib/allocation-ui";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

function statusBadgeKind(status: string): BadgeKind {
  if (status === "Met") return "ok";
  if (status.startsWith("Over")) return "warn";
  if (status.startsWith("Short")) return "danger";
  return "gray";
}

export default function AllocationDemandPage() {
  const { centre, centreId, isAllCentres } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("seva_demand.read");
  const canWrite = can("seva_demand.write");
  const canReadReport = can("reports.allocation.read");

  // Include inactive so demand rows for closed events keep their names;
  // new demand may only be added against active events (picker filters below).
  const { data: events = [] } = useReportEvents(
    canRead ? centreId : null,
    isAllCentres,
    true,
  );
  const eventById = React.useMemo(
    () => new Map(events.map((ev) => [ev.id, ev])),
    [events],
  );
  const eventNameById = React.useMemo(
    () => new Map(events.map((ev) => [ev.id, ev.name])),
    [events],
  );
  const activeEvents = React.useMemo(
    () => events.filter((ev) => ev.is_active),
    [events],
  );
  const { data: tree = [] } = useSevaAreaFullTree();
  const leaves = React.useMemo(() => flattenLeaves(tree), [tree]);

  const demandList = useSevaDemandList(canRead ? centreId : null, isAllCentres);
  const createDemand = useCreateSevaDemand(centreId);
  const updateDemand = useUpdateSevaDemand(centreId);
  const deleteDemand = useSoftDeleteSevaDemand(centreId);

  const report = useAllocationReport(
    { centreId, allCentres: isAllCentres },
    canRead && canReadReport,
  );
  const reportData =
    canReadReport &&
    centreScopeEnabled(centreId, isAllCentres) &&
    !report.isError &&
    !report.isLoading
      ? report.data
      : undefined;
  const gapByKey = React.useMemo(
    () =>
      new Map(
        reportData?.rows.map((r) => [
          r.demand_id ?? `legacy:${r.event_id}:${r.seva_area_id}`,
          r,
        ]),
      ),
    [reportData],
  );

  const [showAddDemand, setShowAddDemand] = React.useState(false);
  const [peopleDemandId, setPeopleDemandId] = React.useState<string | null>(
    null,
  );
  const peopleTrigger = React.useRef<HTMLButtonElement>(null);
  const [demandEventId, setDemandEventId] = React.useState("");

  // The picker needs the catalogue of the event being planned, which for a
  // satellite centre is its parent's. The backend resolves that, so the
  // event's own centre is what gets sent.
  const demandEvent = React.useMemo(
    () => events.find((ev) => ev.id === demandEventId) ?? null,
    [events, demandEventId],
  );
  const {
    data: demandTree = [],
    isLoading: loadingAreas,
    isError: areaLoadFailed,
  } = useSevaAreaFullTree(undefined, demandEvent?.centre_id ?? null);
  const [demandCategoryId, setDemandCategoryId] = React.useState("");
  const [demandLeafId, setDemandLeafId] = React.useState("");
  const [demandCount, setDemandCount] = React.useState("0");
  const [demandNotes, setDemandNotes] = React.useState("");

  const [editingId, setEditingId] = React.useState<string | null>(null);
  const [editCount, setEditCount] = React.useState("");
  const [editNotes, setEditNotes] = React.useState("");
  const [removeDemand, setRemoveDemand] = React.useState<SevaDemandRow | null>(
    null,
  );

  const [search, setSearch] = React.useState("");
  const [eventFilter, setEventFilter] = React.useState("");
  const [categoryFilter, setCategoryFilter] = React.useState("");
  const [areaFilter, setAreaFilter] = React.useState("");

  function clearAllFilters() {
    setSearch("");
    setEventFilter("");
    setCategoryFilter("");
    setAreaFilter("");
  }

  const demandEventTypeId = demandEvent?.event_type_id ?? null;
  // Empty until an event is chosen: an area is only valid against a specific
  // event's type and catalogue, so there is nothing truthful to offer before.
  const demandGroups = React.useMemo(() => {
    if (!demandEventTypeId) return [];
    const leaves = flattenLeaves(demandTree);
    const groups = new Map<
      string,
      { id: string; name: string; leaves: typeof leaves }
    >();
    for (const leaf of leaves) {
      if (leaf.eventTypeId !== demandEventTypeId) continue;
      const id = leaf.categoryId ?? "uncategorised";
      let group = groups.get(id);
      if (!group) {
        group = { id, name: leaf.categoryName ?? "Other areas", leaves: [] };
        groups.set(id, group);
      }
      group.leaves.push(leaf);
    }
    return [...groups.values()];
  }, [demandTree, demandEventTypeId]);
  const visibleGroups = demandCategoryId
    ? demandGroups.filter((group) => group.id === demandCategoryId)
    : demandGroups;
  const validArea = visibleGroups.some((group) =>
    group.leaves.some((leaf) => leaf.id === demandLeafId),
  );

  function isEventClosed(eventId: string): boolean {
    return eventById.get(eventId)?.is_active === false;
  }

  function startEdit(d: SevaDemandRow) {
    if (isEventClosed(d.event_id)) return;
    setEditingId(d.id);
    setEditCount(String(d.required_count));
    setEditNotes(d.notes ?? "");
  }

  function cancelEdit() {
    setEditingId(null);
    setEditCount("");
    setEditNotes("");
  }

  async function onCreateDemand(e: React.FormEvent) {
    e.preventDefault();
    if (!demandEvent?.is_active || !validArea || areaLoadFailed) {
      feedback.error("Choose an event and an area");
      return;
    }
    const count = Number(demandCount);
    if (!Number.isInteger(count) || count < 0) {
      feedback.error("Required count must be zero or a positive integer");
      return;
    }
    try {
      await createDemand.mutateAsync({
        event_id: demandEventId,
        seva_area_id: demandLeafId,
        required_count: count,
        notes: demandNotes.trim() || null,
      });
      feedback.success("Demand saved");
      setDemandCount("0");
      setDemandNotes("");
    } catch (error: unknown) {
      const normalized = normalizeApiError(error, {
        title: "Could not save demand",
        description: "Try again.",
      });
      feedback.error({
        title: normalized.title,
        description: normalized.description,
      });
    }
  }

  async function onSaveEdit(demandId: string) {
    const count = Number(editCount);
    if (!Number.isInteger(count) || count < 0) {
      feedback.error("Required count must be zero or a positive integer");
      return;
    }
    try {
      await updateDemand.mutateAsync({
        demandId,
        body: {
          required_count: count,
          notes: editNotes.trim() || null,
        },
      });
      feedback.success("Demand updated");
      cancelEdit();
    } catch (error: unknown) {
      const normalized = normalizeApiError(error, {
        title: "Could not update demand",
        description: "Try again.",
      });
      feedback.error({
        title: normalized.title,
        description: normalized.description,
      });
    }
  }

  const allRows = React.useMemo(() => demandList.data ?? [], [demandList.data]);

  // Faceted filter options — only events/areas that currently have demand
  // rows, matching the design's dynamically-derived filter lists.
  const eventOptions = React.useMemo(() => {
    const seen = new Map<string, string>();
    for (const d of allRows) {
      if (!seen.has(d.event_id)) {
        const name = eventNameById.get(d.event_id) ?? "Unknown event";
        const closed = eventById.get(d.event_id)?.is_active === false;
        seen.set(d.event_id, closed ? `${name} (closed)` : name);
      }
    }
    return Array.from(seen, ([value, label]) => ({ value, label }));
  }, [allRows, eventNameById, eventById]);
  const leafById = React.useMemo(
    () => new Map(leaves.map((leaf) => [leaf.id, leaf])),
    [leaves],
  );
  const eventRows = React.useMemo(
    () =>
      allRows
        .filter((d) => !eventFilter || d.event_id === eventFilter)
        .map((d) => {
          const leaf = leafById.get(d.seva_area_id);
          return {
            demand: d,
            category: d.category_name ?? leaf?.categoryName ?? "",
            area: d.sub_area_name ?? d.area_name ?? leaf?.leafName ?? "",
          };
        }),
    [allRows, eventFilter, leafById],
  );
  const categoryOptions = [
    ...new Set(eventRows.map((r) => r.category).filter(Boolean)),
  ].sort();
  const categoryRows = eventRows.filter(
    (r) => !categoryFilter || r.category === categoryFilter,
  );
  const areaOptions = [
    ...new Set(categoryRows.map((r) => r.area).filter(Boolean)),
  ].sort();

  const q = search.trim().toLowerCase();
  const rows = categoryRows.filter(
    ({ demand, category, area }) =>
      (!areaFilter || area === areaFilter) &&
      (!q ||
        [eventNameById.get(demand.event_id), category, area].some((label) =>
          label?.toLowerCase().includes(q),
        )),
  );
  const showRows =
    !demandList.isLoading && !demandList.isError && rows.length > 0;
  const reviewedRow =
    peopleDemandId && showRows
      ? rows.find(({ demand }) => demand.id === peopleDemandId)
      : undefined;
  // A count of zero is still reviewable. Losing read permission is not.
  const reviewedGap = reviewedRow && gapByKey.get(reviewedRow.demand.id);

  if (meLoading) {
    return <div className="page fade-in empty">Loading…</div>;
  }

  if (!canRead) {
    return (
      <div className="page fade-in field-sheet field-sheet-list">
        <h1 className="title">Allocation</h1>
        <p className="subtitle">
          You need <code>seva_demand.read</code> to view planned demand.
        </p>
      </div>
    );
  }

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} · Allocation</div>
          <h1 className="title">Allocation</h1>
          <p className="subtitle">
            Required and allocated places by event and sub-area.{" "}
            {canReadReport && (
              <Link href="/reports/allocation">Open allocation report</Link>
            )}
          </p>
        </div>
        <Can permission="seva_demand.write">
          <SimsActionButton
            type="button"
            className="btn btn-primary"
            onClick={() => setShowAddDemand((v) => !v)}
          >
            <Icon name="plus" style={{ width: 15, height: 15 }} />
            {showAddDemand ? "Close" : "Add allocation demand"}
          </SimsActionButton>
        </Can>
      </div>

      {showAddDemand && (
        <Can permission="seva_demand.write">
          <SimsFormSurface
            onSubmit={onCreateDemand}
            className="card card-pad"
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
              gap: 12,
              alignItems: "end",
              marginBottom: 16,
            }}
          >
            <Field label="Event">
              <select
                style={inputStyle}
                value={demandEventId}
                onChange={(e) => {
                  setDemandEventId(e.target.value);
                  setDemandCategoryId("");
                  setDemandLeafId("");
                }}
                required
              >
                <option value="">Select…</option>
                {activeEvents.map((ev) => (
                  <option key={ev.id} value={ev.id}>
                    {ev.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Category">
              <select
                style={inputStyle}
                value={demandCategoryId}
                disabled={!demandGroups.length || areaLoadFailed}
                onChange={(e) => {
                  setDemandCategoryId(e.target.value);
                  setDemandLeafId("");
                }}
              >
                <option value="">All categories</option>
                {demandGroups.map((group) => (
                  <option key={group.id} value={group.id}>
                    {group.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Area">
              <select
                style={inputStyle}
                value={validArea ? demandLeafId : ""}
                disabled={!visibleGroups.length || areaLoadFailed}
                onChange={(e) => setDemandLeafId(e.target.value)}
                required
              >
                <option value="">
                  {!demandEvent
                    ? "Choose an event first"
                    : loadingAreas
                      ? "Loading areas…"
                      : areaLoadFailed
                        ? "Could not load areas"
                        : visibleGroups.length
                          ? "Choose an area"
                          : "No areas for this event"}
                </option>
                {visibleGroups.map((group) => (
                  <optgroup key={group.id} label={group.name}>
                    {group.leaves.map((leaf) => (
                      <option key={leaf.id} value={leaf.id}>
                        {leaf.areaName && leaf.areaName !== leaf.leafName
                          ? leaf.areaName + " · " + leaf.leafName
                          : leaf.leafName}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
            </Field>
            <Field label="Required">
              <input
                style={inputStyle}
                type="number"
                min={0}
                step={1}
                value={demandCount}
                onChange={(e) => setDemandCount(e.target.value)}
                required
              />
            </Field>
            <Field label="Notes">
              <input
                style={inputStyle}
                maxLength={255}
                value={demandNotes}
                onChange={(e) => setDemandNotes(e.target.value)}
              />
            </Field>
            <SimsActionButton
              type="submit"
              className="btn btn-primary"
              disabled={
                createDemand.isPending ||
                !demandEvent?.is_active ||
                !validArea ||
                areaLoadFailed
              }
              style={{ height: 38 }}
            >
              {createDemand.isPending ? "Saving…" : "+ Add"}
            </SimsActionButton>
          </SimsFormSurface>
        </Can>
      )}

      <SimsSurface
        className="card card-pad list-toolbar"
        style={{ marginBottom: 16 }}
      >
        <div className="searchbar list-toolbar-search">
          <Icon name="search" />
          <input
            aria-label="Search demand"
            placeholder="Search event, category or area…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <select
          className="toolbar-select"
          aria-label="Filter by event"
          value={eventFilter}
          onChange={(e) => {
            setEventFilter(e.target.value);
            setCategoryFilter("");
            setAreaFilter("");
          }}
        >
          <option value="">All events</option>
          {eventOptions.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
        <select
          className="toolbar-select"
          aria-label="Filter by category"
          value={categoryFilter}
          onChange={(e) => {
            setCategoryFilter(e.target.value);
            setAreaFilter("");
          }}
        >
          <option value="">All categories</option>
          {categoryOptions.map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </select>
        <select
          className="toolbar-select"
          aria-label="Filter by area"
          value={areaFilter}
          onChange={(e) => setAreaFilter(e.target.value)}
        >
          <option value="">All areas</option>
          {areaOptions.map((a) => (
            <option key={a} value={a}>
              {a}
            </option>
          ))}
        </select>
        <SimsActionButton
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={clearAllFilters}
        >
          Clear All
        </SimsActionButton>
        {!demandList.isLoading && !demandList.isError && (
          <span className="muted list-toolbar-results">
            {rows.length.toLocaleString()} results
          </span>
        )}
      </SimsSurface>

      {demandList.isError && (
        <SimsSurface
          className="empty card card-pad"
          style={{ marginBottom: 16 }}
        >
          Could not load demand rows. Please retry.{" "}
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => demandList.refetch()}
          >
            Retry
          </SimsActionButton>
        </SimsSurface>
      )}

      {demandList.isLoading && (
        <SimsSurface className="empty card card-pad">
          Loading demand…
        </SimsSurface>
      )}
      {!demandList.isLoading && !demandList.isError && rows.length === 0 && (
        <SimsSurface className="empty card card-pad">
          No allocation demand matches these filters.
        </SimsSurface>
      )}

      {showRows &&
        (!canReadReport ? (
          <p role="note">
            Allocation counts require report access. You can still view demand.
          </p>
        ) : report.isError ? (
          <p role="alert">
            Could not load allocation counts.{" "}
            <SimsActionButton
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => void report.refetch()}
            >
              Retry report
            </SimsActionButton>
          </p>
        ) : report.isLoading ? (
          <p role="status">Loading allocation counts…</p>
        ) : !reportData ? (
          <p role="note">
            Allocation counts are unavailable for this selection.
          </p>
        ) : null)}
      {showRows && (
        <SimsSurface className="card" style={{ overflow: "auto" }}>
          <SimsRecordsTable className="tbl">
            <thead>
              <tr>
                <th>Event</th>
                <th>Area</th>
                <th>Req.</th>
                <th>Alloc.</th>
                <th>Var.</th>
                <th>Status</th>
                <th>Notes</th>
                {canWrite && <th style={{ width: 70 }} />}
              </tr>
            </thead>
            <tbody>
              {rows.map(({ demand: d, category, area }) => {
                const closed = isEventClosed(d.event_id);
                const editing = editingId === d.id && !closed;
                const gap =
                  gapByKey.get(d.id) ??
                  gapByKey.get(`legacy:${d.event_id}:${d.seva_area_id}`);
                const eventName =
                  eventNameById.get(d.event_id) ?? "Unknown event";
                const canOpenPeople =
                  gap?.can_view_people && gap.demand_id === d.id;
                return (
                  <tr key={d.id} style={{ cursor: "default" }}>
                    <td style={{ fontWeight: 600 }}>
                      <div
                        className="row"
                        style={{ gap: 8, alignItems: "center" }}
                      >
                        <span>{eventName}</span>
                        {closed && <Badge kind="gray">Closed</Badge>}
                      </div>
                    </td>
                    <td>
                      {area || "—"}
                      {category && (
                        <div className="muted" style={{ fontSize: 12 }}>
                          {category}
                        </div>
                      )}
                    </td>
                    <td>
                      {editing ? (
                        <input
                          style={{ ...inputStyle, width: 80 }}
                          type="number"
                          min={0}
                          step={1}
                          value={editCount}
                          onChange={(e) => setEditCount(e.target.value)}
                        />
                      ) : (
                        d.required_count
                      )}
                    </td>
                    <td>
                      {gap && canOpenPeople ? (
                        <SimsActionButton
                          type="button"
                          className="btn btn-ghost btn-sm"
                          aria-haspopup="dialog"
                          onClick={(e) => {
                            peopleTrigger.current = e.currentTarget;
                            setPeopleDemandId(d.id);
                          }}
                        >
                          <span>
                            <AllocatedCount row={gap} />
                          </span>
                          <span className="sr-only">
                            Show people allocated to {area || "this area"} for{" "}
                            {eventName}
                          </span>
                          <span aria-hidden="true">Review</span>
                        </SimsActionButton>
                      ) : gap ? (
                        <AllocatedCount row={gap} />
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>{gap?.variance ?? "—"}</td>
                    <td>
                      {gap ? (
                        <Badge kind={statusBadgeKind(gap.status)}>
                          {gap.status}
                        </Badge>
                      ) : reportData ? (
                        "Not in report"
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      {editing ? (
                        <input
                          style={inputStyle}
                          maxLength={255}
                          value={editNotes}
                          onChange={(e) => setEditNotes(e.target.value)}
                        />
                      ) : (
                        (d.notes ?? "—")
                      )}
                    </td>
                    {canWrite && (
                      <td style={{ whiteSpace: "nowrap" }}>
                        {closed ? (
                          <span className="faint" style={{ fontSize: 12 }}>
                            Read only
                          </span>
                        ) : editing ? (
                          <div className="row" style={{ gap: 6 }}>
                            <SimsActionButton
                              type="button"
                              className="btn btn-primary btn-sm"
                              disabled={updateDemand.isPending}
                              onClick={() => onSaveEdit(d.id)}
                            >
                              Save
                            </SimsActionButton>
                            <SimsActionButton
                              type="button"
                              className="btn btn-ghost btn-sm"
                              onClick={cancelEdit}
                            >
                              Cancel
                            </SimsActionButton>
                          </div>
                        ) : (
                          <div className="row" style={{ gap: 4 }}>
                            <button
                              type="button"
                              className="icon-btn"
                              aria-label="Edit demand"
                              title="Edit"
                              onClick={() => startEdit(d)}
                            >
                              <Icon
                                name="edit"
                                style={{ width: 14, height: 14 }}
                              />
                            </button>
                            <button
                              type="button"
                              className="icon-btn"
                              aria-label="Remove demand"
                              title="Remove"
                              disabled={deleteDemand.isPending}
                              onClick={() => setRemoveDemand(d)}
                            >
                              <Icon
                                name="x"
                                style={{ width: 14, height: 14 }}
                              />
                            </button>
                          </div>
                        )}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </SimsRecordsTable>
        </SimsSurface>
      )}
      {reviewedRow &&
        reviewedGap?.can_view_people &&
        reviewedGap.demand_id === reviewedRow.demand.id && (
          <AllocatedPeople
            key={reviewedRow.demand.id}
            id={"allocated-people-" + reviewedRow.demand.id}
            demandId={reviewedRow.demand.id}
            eventId={reviewedRow.demand.event_id}
            eventName={
              eventNameById.get(reviewedRow.demand.event_id) ?? "Unknown event"
            }
            area={reviewedRow.area || "this area"}
            basis={reviewedGap.allocation_source ?? "operational_seva"}
            onClose={() => setPeopleDemandId(null)}
            triggerRef={peopleTrigger}
          />
        )}
      <ConfirmDialog
        open={removeDemand !== null}
        onOpenChange={(open) => {
          if (!open) setRemoveDemand(null);
        }}
        title="Remove this demand?"
        description="This demand row will be soft-deleted and removed from the planning list."
        consequences={[
          "The required count will no longer contribute to allocation planning.",
        ]}
        confirmLabel="Remove demand"
        destructive
        pending={deleteDemand.isPending}
        onConfirm={async () => {
          if (!removeDemand) return;
          try {
            await deleteDemand.mutateAsync(removeDemand.id);
            feedback.success("Demand removed");
            setRemoveDemand(null);
          } catch (error: unknown) {
            throw normalizeApiError(error, {
              title: "Could not remove demand",
              description: "Try again.",
            });
          }
        }}
      />
    </div>
  );
}
