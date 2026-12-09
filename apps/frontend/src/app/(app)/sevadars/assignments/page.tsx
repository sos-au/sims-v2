"use client";

/**
 * Seva Assignments — the legacy Seva admin changelist, rebuilt in the v2
 * design system. Lists every seva assignment in scope with the legacy
 * filters (centre via the global switcher, event, category, area, role,
 * status, search), legacy columns (photo, sevadar, event, category, area,
 * sub-area, role, status, start, comments — plus end date), CSV export of
 * the filtered list or the selected rows, per-row edit/finish, and bulk
 * assignment of one seva to many sevadars.
 */
import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import {
  Avatar,
  Badge,
  Field,
  fullName,
  inputStyle,
  roleLabel,
} from "@/components/primitives";
import { Pagination } from "@/components/pagination";
import { SelectionActionBar } from "@/components/selection-action-bar";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { BulkAssignDialog } from "@/components/sevadars/bulk-assign-dialog";
import { FinishSevaDialog } from "@/components/sevadars/finish-seva-dialog";
import { SevadarViewNav } from "@/components/sevadars/sevadar-view-nav";
import { SevaDialog } from "@/components/sevadars/seva-dialog";
import { useCentre } from "@/components/centre-context";
import { feedback } from "@/lib/feedback";
import { fileUrl } from "@/lib/api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { useSevaAreaFullTree } from "@/lib/areas-api";
import { useReportEvents } from "@/lib/allocation-api";
import { downloadSevaAssignmentListCsv } from "@/lib/people-api";
import {
  bulkFinishSeva,
  SEVA_ASSIGNMENTS_KEY,
  useSevaAssignments,
} from "@/lib/seva-assignments-api";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { getTodayIsoDate } from "@/lib/utils";
import type { SevaAssignmentRow, SevaRecord, SevaRole } from "@/lib/api-types";

const PAGE_SIZE = 50;
const MAX_SELECTION = 500;

const STATUS_OPTIONS = [
  { value: "", label: "All statuses" },
  { value: "ACTIVE", label: "Active" },
  { value: "INACTIVE", label: "Inactive" },
  { value: "CLOSED", label: "Closed" },
];

const ROLE_OPTIONS: { value: "" | SevaRole; label: string }[] = [
  { value: "", label: "Any role" },
  { value: "SEVADAR", label: "Sevadar" },
  { value: "HEAD_SEVADAR", label: "Head Sevadar" },
  { value: "SECOND_INCHARGE", label: "Second Incharge" },
  { value: "RELIEF_SEVADAR", label: "Relief Sevadar" },
  { value: "ASSISTANT_SECRETARY", label: "Assistant Secretary" },
  { value: "TREASURER", label: "Treasurer" },
  { value: "CONVENOR", label: "Convenor" },
  { value: "SECRETARY", label: "Secretary" },
  { value: "NATIONAL_TREASURER", label: "National Treasurer" },
  { value: "CHAIRMAN", label: "Chairman" },
  { value: "REPRESENTATIVE", label: "Representative" },
  { value: "THIRD_INCHARGE", label: "Third Incharge" },
  { value: "SECONDARY", label: "Secondary" },
  { value: "SECONDARY_BEFORE", label: "Secondary (Before)" },
  { value: "SECONDARY_AFTER", label: "Secondary (After)" },
];

function toSevaRecord(row: SevaAssignmentRow): SevaRecord {
  return {
    id: row.id,
    seva_area_id: row.seva_area_id,
    category: row.category,
    area: row.area,
    sub_area: row.sub_area,
    role: row.role as SevaRecord["role"],
    status: row.status,
    start_date: row.start_date,
    end_date: row.end_date,
    event_id: row.event_id,
    event_name: row.event_name,
    comments: row.comments,
  };
}

function statusBadge(status: string) {
  if (status === "ACTIVE") return <Badge kind="ok">Active</Badge>;
  if (status === "CLOSED") return <Badge kind="gray">Closed</Badge>;
  return <Badge kind="gray">Inactive</Badge>;
}

export default function SevaAssignmentsPage() {
  const qc = useQueryClient();
  const { centre, centreId, isAllCentres } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("sevadar.read");

  const [search, setSearch] = React.useState("");
  const [debounced, setDebounced] = React.useState("");
  const [eventId, setEventId] = React.useState("");
  const [category, setCategory] = React.useState("All");
  const [areaId, setAreaId] = React.useState("");
  const [status, setStatus] = React.useState("");
  const [role, setRole] = React.useState<"" | SevaRole>("");
  const [moreOpen, setMoreOpen] = React.useState(false);
  const [page, setPage] = React.useState(0);
  const [selected, setSelected] = React.useState<Set<string>>(new Set());
  // Distinct sevadars behind the selected rows (a sevadar can hold several
  // rows); counts track how many selected rows each sevadar came from.
  const [selectedSevadars, setSelectedSevadars] = React.useState<
    Map<string, { label: string; count: number }>
  >(new Map());
  const [assignOpen, setAssignOpen] = React.useState(false);
  const [editRow, setEditRow] = React.useState<SevaAssignmentRow | null>(null);
  const [finishRow, setFinishRow] = React.useState<SevaAssignmentRow | null>(
    null,
  );
  const [bulkFinishOpen, setBulkFinishOpen] = React.useState(false);
  const [exporting, setExporting] = React.useState(false);

  React.useEffect(() => {
    const t = setTimeout(() => setDebounced(search), 300);
    return () => clearTimeout(t);
  }, [search]);

  const filterSignature = [
    centreId,
    isAllCentres,
    debounced,
    eventId,
    category,
    areaId,
    status,
    role,
  ].join("|");
  const signatureRef = React.useRef(filterSignature);
  React.useEffect(() => {
    if (signatureRef.current !== filterSignature) {
      signatureRef.current = filterSignature;
      setPage(0);
      setSelected(new Set());
      setSelectedSevadars(new Map());
    }
  }, [filterSignature]);

  const { data: events = [] } = useReportEvents(centreId, isAllCentres, true);
  const { data: tree = [] } = useSevaAreaFullTree(undefined, centreId);
  const categoryOptions = React.useMemo(
    () => Array.from(new Set(tree.map((c) => c.name))).sort(),
    [tree],
  );
  const areaOptions = React.useMemo(() => {
    const roots =
      category === "All" ? tree : tree.filter((c) => c.name === category);
    const seen = new Map<string, string>();
    for (const root of roots)
      for (const area of root.children ?? []) {
        // Hidden everywhere else and never directly assignable.
        if (area.name === "Attendance Register") continue;
        seen.set(area.id, area.name);
      }
    return Array.from(seen, ([value, label]) => ({ value, label })).sort(
      (a, b) => a.label.localeCompare(b.label),
    );
  }, [tree, category]);

  const { data, isLoading, isFetching, isError, refetch } = useSevaAssignments(
    {
      centreId,
      allCentres: isAllCentres,
      category,
      status: status || null,
      role: role || null,
      sevaAreaId: areaId || null,
      eventId: eventId || null,
      search: debounced || null,
      offset: page * PAGE_SIZE,
      limit: PAGE_SIZE,
    },
    canRead,
  );
  const rows = data?.items ?? [];
  const total = data?.total ?? 0;

  const exportParams = {
    centreId,
    category,
    status: status || undefined,
    role: role || undefined,
    sevaAreaId: areaId || undefined,
    eventId: eventId || undefined,
    search: debounced || undefined,
  };

  async function runExport() {
    setExporting(true);
    try {
      await withTotpStepUp(() =>
        downloadSevaAssignmentListCsv({ ...exportParams }),
      );
      feedback.success("Seva assignment CSV downloaded");
    } catch (error) {
      feedback.errorFrom(error, {
        title: "Could not export seva assignments",
        description: "Check export permission or MFA, then try again.",
      });
    } finally {
      setExporting(false);
    }
  }

  function clearAllFilters() {
    setSearch("");
    setDebounced("");
    setEventId("");
    setCategory("All");
    setAreaId("");
    setStatus("");
    setRole("");
    setMoreOpen(false);
  }

  function trackSevadar(
    map: Map<string, { label: string; count: number }>,
    row: SevaAssignmentRow,
    delta: 1 | -1,
  ) {
    const entry = map.get(row.sevadar_id);
    const count = (entry?.count ?? 0) + delta;
    if (count <= 0) map.delete(row.sevadar_id);
    else
      map.set(row.sevadar_id, {
        label:
          entry?.label ??
          `${row.first_name ?? ""} ${row.last_name ?? ""}`.trim(),
        count,
      });
  }

  function clearSelection() {
    setSelected(new Set());
    setSelectedSevadars(new Map());
  }

  function toggleSelected(row: SevaAssignmentRow) {
    const adding = !selected.has(row.id);
    if (adding && selected.size >= MAX_SELECTION) {
      feedback.error(`Select no more than ${MAX_SELECTION} records.`);
      return;
    }
    setSelected((current) => {
      const next = new Set(current);
      if (adding) next.add(row.id);
      else next.delete(row.id);
      return next;
    });
    setSelectedSevadars((current) => {
      const next = new Map(current);
      trackSevadar(next, row, adding ? 1 : -1);
      return next;
    });
  }

  const pageIds = rows.map((r) => r.id);
  const allPageSelected =
    pageIds.length > 0 && pageIds.every((id) => selected.has(id));
  function togglePageSelection() {
    if (allPageSelected) {
      const removed = rows.filter((r) => selected.has(r.id));
      setSelected((current) => {
        const next = new Set(current);
        pageIds.forEach((id) => next.delete(id));
        return next;
      });
      setSelectedSevadars((current) => {
        const next = new Map(current);
        for (const row of removed) trackSevadar(next, row, -1);
        return next;
      });
      return;
    }
    const added = rows
      .filter((r) => !selected.has(r.id))
      .slice(0, Math.max(0, MAX_SELECTION - selected.size));
    if (added.length === 0) return;
    setSelected((current) => {
      const next = new Set(current);
      for (const row of added) next.add(row.id);
      return next;
    });
    setSelectedSevadars((current) => {
      const next = new Map(current);
      for (const row of added) trackSevadar(next, row, 1);
      return next;
    });
  }

  const selectedSevadarList = Array.from(selectedSevadars, ([id, v]) => ({
    id,
    label: v.label,
  }));

  const selectedActiveIds = rows
    .filter((r) => selected.has(r.id) && r.status === "ACTIVE")
    .map((r) => r.id);

  if (meLoading) return <div className="page fade-in empty">Loading…</div>;
  if (!canRead) {
    return (
      <div className="page fade-in">
        <p className="subtitle">
          You do not have permission to view seva assignments.
        </p>
      </div>
    );
  }

  return (
    <div className="page page-wide fade-in">
      <div className="page-head">
        <div>
          <div className="eyebrow">
            {isAllCentres ? "All centres" : (centre?.name ?? "Centre")}
          </div>
          <h1 className="title">Sevadars</h1>
          <p className="subtitle">
            Review seva assignments, assign people in bulk, or finish an
            assignment.
          </p>
        </div>
        <div className="row" style={{ gap: 8 }}>
          <Can permission="seva.export" centreId={centreId}>
            <SimsActionButton
              type="button"
              className="btn btn-ghost"
              disabled={exporting || isLoading}
              onClick={() => void runExport()}
            >
              <Icon name="download" style={{ width: 14, height: 14 }} />
              {exporting ? "Exporting…" : "Download CSV"}
            </SimsActionButton>
          </Can>
          <Can permission="sevadar.write" centreId={centreId}>
            <SimsActionButton
              type="button"
              className="btn btn-primary"
              onClick={() => setAssignOpen(true)}
            >
              <Icon name="plus" style={{ width: 14, height: 14 }} /> Assign seva
            </SimsActionButton>
          </Can>
        </div>
      </div>

      <SevadarViewNav current="/sevadars/assignments" />

      <SimsSurface className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="list-toolbar">
          <div className="searchbar list-toolbar-search">
            <Icon name="search" />
            <input
              placeholder="Search sevadar, phone or ID…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <select
            className="toolbar-select"
            aria-label="Event"
            value={eventId}
            onChange={(e) => setEventId(e.target.value)}
          >
            <option value="">All events</option>
            {events.map((ev) => (
              <option key={ev.id} value={ev.id}>
                {ev.name}
              </option>
            ))}
          </select>
          <select
            className="toolbar-select"
            aria-label="Category"
            value={category}
            onChange={(e) => {
              setCategory(e.target.value);
              setAreaId("");
            }}
          >
            <option value="All">All categories</option>
            {categoryOptions.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
          <select
            className="toolbar-select"
            aria-label="Seva area"
            value={areaId}
            onChange={(e) => setAreaId(e.target.value)}
          >
            <option value="">All areas</option>
            {areaOptions.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <select
            className="toolbar-select"
            aria-label="Status"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            {STATUS_OPTIONS.map((o) => (
              <option key={o.value || "all"} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => setMoreOpen((v) => !v)}
          >
            More filters
          </SimsActionButton>
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={clearAllFilters}
          >
            Clear All
          </SimsActionButton>
          <span className="muted list-toolbar-results">
            {total.toLocaleString()} results
          </span>
        </div>

        {moreOpen && (
          <div
            className="filter-panel-grid"
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
              gap: 12,
              marginTop: 14,
              paddingTop: 14,
              borderTop: "1px solid var(--line-soft)",
            }}
          >
            <Field label="Role">
              <select
                style={inputStyle}
                value={role}
                onChange={(e) => {
                  const next = ROLE_OPTIONS.find(
                    (o) => o.value === e.target.value,
                  )?.value;
                  if (next !== undefined) setRole(next);
                }}
              >
                {ROLE_OPTIONS.map((r) => (
                  <option key={r.value || "any"} value={r.value}>
                    {r.label}
                  </option>
                ))}
              </select>
            </Field>
          </div>
        )}
      </SimsSurface>

      {selected.size > 0 && (
        <SelectionActionBar count={selected.size} onClear={clearSelection}>
          <Can permission="sevadar.write" centreId={centreId}>
            <SimsActionButton
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={selectedActiveIds.length === 0}
              title={
                selectedActiveIds.length === 0
                  ? "Only active assignments can be finished"
                  : undefined
              }
              onClick={() => setBulkFinishOpen(true)}
            >
              <Icon name="flag" style={{ width: 14, height: 14 }} /> Finish
              selected ({selectedActiveIds.length} active)
            </SimsActionButton>
          </Can>
        </SelectionActionBar>
      )}

      {isError && (
        <SimsSurface
          className="empty card card-pad"
          style={{ marginBottom: 16 }}
        >
          Could not load seva assignments.{" "}
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => void refetch()}
          >
            Retry
          </SimsActionButton>
        </SimsSurface>
      )}
      {isLoading && (
        <SimsSurface className="empty card card-pad">Loading…</SimsSurface>
      )}
      {!isLoading && !isError && rows.length === 0 && (
        <SimsSurface className="empty card card-pad">
          No seva assignments match these filters.
        </SimsSurface>
      )}

      {!isLoading && rows.length > 0 && (
        <SimsSurface className="card" style={{ overflow: "auto" }}>
          <SimsRecordsTable className="tbl">
            <thead>
              <tr>
                <th style={{ width: 36 }}>
                  <input
                    type="checkbox"
                    aria-label="Select page"
                    checked={allPageSelected}
                    onChange={togglePageSelection}
                  />
                </th>
                <th>Sevadar</th>
                <th>Event</th>
                <th>Category</th>
                <th>Area</th>
                <th>Sub-area</th>
                <th>Role</th>
                <th>Status</th>
                <th>Start</th>
                <th>End</th>
                <th>Comments</th>
                <th style={{ width: 150 }} />
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const name = fullName(row.first_name, row.last_name) || "—";
                return (
                  <tr key={row.id}>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={`Select ${name}`}
                        checked={selected.has(row.id)}
                        onChange={() => toggleSelected(row)}
                      />
                    </td>
                    <td>
                      <div className="row" style={{ gap: 10 }}>
                        <Avatar
                          name={name}
                          size={30}
                          src={fileUrl(row.photo_url)}
                        />
                        <div style={{ minWidth: 0 }}>
                          <Link
                            href={`/sevadars/${row.sevadar_id}?tab=${encodeURIComponent("Seva history")}`}
                            style={{ fontWeight: 600, color: "var(--indigo)" }}
                          >
                            {name}
                          </Link>
                          <div className="faint" style={{ fontSize: 12 }}>
                            {row.sevadar_ref ?? ""}
                            {row.mobile ? ` · ${row.mobile}` : ""}
                            {isAllCentres ? ` · ${row.centre_name}` : ""}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="faint">{row.event_name ?? "—"}</td>
                    <td className="faint">{row.category ?? "—"}</td>
                    <td className="faint">{row.area ?? "—"}</td>
                    <td className="faint">{row.sub_area ?? "—"}</td>
                    <td className="faint">{roleLabel(row.role)}</td>
                    <td>{statusBadge(row.status)}</td>
                    <td className="faint">{row.start_date ?? "—"}</td>
                    <td className="faint">{row.end_date ?? "—"}</td>
                    <td
                      className="faint"
                      style={{
                        maxWidth: 180,
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                      }}
                      title={row.comments ?? undefined}
                    >
                      {row.comments ?? "—"}
                    </td>
                    <td>
                      <Can permission="sevadar.write" centreId={row.centre_id}>
                        <div className="row" style={{ gap: 6 }}>
                          {row.status === "ACTIVE" && (
                            <SimsActionButton
                              type="button"
                              className="btn btn-ghost btn-sm"
                              onClick={() => setFinishRow(row)}
                            >
                              <Icon
                                name="flag"
                                style={{ width: 13, height: 13 }}
                              />{" "}
                              Finish
                            </SimsActionButton>
                          )}
                          <SimsActionButton
                            type="button"
                            className="btn btn-ghost btn-sm"
                            onClick={() => setEditRow(row)}
                          >
                            <Icon
                              name="edit"
                              style={{ width: 13, height: 13 }}
                            />{" "}
                            Edit
                          </SimsActionButton>
                        </div>
                      </Can>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </SimsRecordsTable>
        </SimsSurface>
      )}

      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={total}
        isFetching={isFetching}
        onPage={setPage}
        style={{ marginTop: 14 }}
      />

      <BulkAssignDialog
        open={assignOpen}
        onOpenChange={setAssignOpen}
        initialSevadars={selectedSevadarList}
        onAssigned={clearSelection}
      />
      {editRow && (
        <SevaDialog
          open={!!editRow}
          onOpenChange={(v) => !v && setEditRow(null)}
          sevadarId={editRow.sevadar_id}
          seva={toSevaRecord(editRow)}
        />
      )}
      {finishRow && (
        <FinishSevaDialog
          open={!!finishRow}
          onOpenChange={(v) => !v && setFinishRow(null)}
          sevadarId={finishRow.sevadar_id}
          seva={toSevaRecord(finishRow)}
        />
      )}
      <BulkFinishDialog
        open={bulkFinishOpen}
        onOpenChange={setBulkFinishOpen}
        count={selectedActiveIds.length}
        onConfirm={async (endDate) => {
          try {
            const records = await bulkFinishSeva(selectedActiveIds, endDate);
            void qc.invalidateQueries({ queryKey: [SEVA_ASSIGNMENTS_KEY] });
            clearSelection();
            feedback.success(
              `Finished ${records.length} seva assignment${records.length === 1 ? "" : "s"}`,
            );
            return true;
          } catch (error) {
            feedback.errorFrom(error, {
              title: "Nothing was finished",
              description:
                "No assignments were closed — fix the problem and try again.",
            });
            return false;
          }
        }}
      />
    </div>
  );
}

function BulkFinishDialog({
  open,
  onOpenChange,
  count,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  count: number;
  onConfirm: (endDate: string) => Promise<boolean>;
}) {
  const [endDate, setEndDate] = React.useState(() => getTodayIsoDate());
  const [running, setRunning] = React.useState(false);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent
          showCloseButton={false}
          className="p-0 sm:max-w-[440px] overflow-hidden gap-0"
        >
          <div
            className="card-pad"
            style={{ borderBottom: "1px solid var(--line)" }}
          >
            <h2 className="sec" style={{ fontSize: 17 }}>
              Finish selected seva
            </h2>
            <div className="sec-sub" style={{ marginTop: 3 }}>
              Close {count} active assignment{count === 1 ? "" : "s"} with the
              same end date
            </div>
          </div>
          <div className="card-pad">
            <Field label="End date">
              <input
                style={inputStyle}
                type="date"
                value={endDate}
                onChange={(e) => setEndDate(e.target.value)}
              />
            </Field>
          </div>
          <div
            className="card-pad"
            style={{ borderTop: "1px solid var(--line)" }}
          >
            <div
              className="row"
              style={{ justifyContent: "flex-end", gap: 10 }}
            >
              <SimsActionButton
                type="button"
                className="btn btn-ghost"
                disabled={running}
                onClick={() => onOpenChange(false)}
              >
                Cancel
              </SimsActionButton>
              <SimsActionButton
                type="button"
                className="btn btn-primary"
                disabled={running || !endDate || count === 0}
                onClick={async () => {
                  setRunning(true);
                  try {
                    if (await onConfirm(endDate)) onOpenChange(false);
                  } finally {
                    setRunning(false);
                  }
                }}
              >
                <Icon name="check" /> {running ? "Finishing…" : "Finish seva"}
              </SimsActionButton>
            </div>
          </div>
        </DialogContent>
      )}
    </Dialog>
  );
}
