"use client";

/**
 * Allocation-gap report (Spec 10 / Decision 029) — read-only Met/Over/Short + CSV.
 * Demand planning lives at /allocation (Spec 06). The toolbar has search and
 * Event; "More filters" narrows that event by Category -> Area -> Sub-area.
 * Each level is disabled until its parent is chosen and lists only the
 * children of that parent, as in the seva dialogs. Table columns
 * trimmed to match the design (Event/Area/Req./Alloc./Status) — the KPI
 * tiles above already are the totals, so the old table-footer TOTAL row is
 * redundant with them and dropped.
 */
import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { feedback } from "@/lib/feedback";
import { Can } from "@/components/can";
import { AllocatedCount } from "@/components/allocation/allocated-count";
import { Icon } from "@/components/icon";
import { Badge, Field, Stat, inputStyle } from "@/components/primitives";
import type { BadgeKind } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { centreScopeEnabled } from "@/lib/centre-scope";
import { useSevaAreaFullTree } from "@/lib/areas-api";
import {
  downloadAllocationCsv,
  useAllocationReport,
  useReportEvents,
} from "@/lib/allocation-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

function statusBadgeKind(status: string): BadgeKind {
  if (status === "Met") return "ok";
  if (status.startsWith("Over")) return "warn";
  if (status.startsWith("Short")) return "danger";
  return "gray";
}

export default function AllocationReportPage() {
  const { centre, centreId, isAllCentres } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("reports.allocation.read");

  const [search, setSearch] = React.useState("");
  const [eventId, setEventId] = React.useState("");
  const [areaId, setAreaId] = React.useState("");
  const [categoryId, setCategoryId] = React.useState("");
  const [subAreaId, setSubAreaId] = React.useState("");
  const [moreOpen, setMoreOpen] = React.useState(false);
  const [exporting, setExporting] = React.useState(false);
  const { data: events = [] } = useReportEvents(centreId, isAllCentres);
  const selectedEvent = React.useMemo(
    () => events.find((event) => event.id === eventId) ?? null,
    [events, eventId],
  );
  // The event's own centre: the backend gives a satellite its parent's
  // catalogue. Nothing is fetched until an event is chosen.
  const { data: tree = [] } = useSevaAreaFullTree(
    undefined,
    selectedEvent?.centre_id ?? null,
  );
  const eventTypeId = selectedEvent?.event_type_id ?? null;
  const categories = React.useMemo(
    () =>
      eventTypeId
        ? tree.filter((category) => category.event_type_id === eventTypeId)
        : [],
    [eventTypeId, tree],
  );
  const areas = React.useMemo(
    () => categories.find((c) => c.id === categoryId)?.children ?? [],
    [categories, categoryId],
  );
  const subAreas = React.useMemo(
    () => areas.find((a) => a.id === areaId)?.children ?? [],
    [areas, areaId],
  );

  const filters = {
    centreId,
    allCentres: isAllCentres,
    eventId: eventId || null,
    categoryId: categoryId || null,
    areaId: areaId || null,
    subAreaId: subAreaId || null,
  };

  const { data, isLoading, isError, refetch } = useAllocationReport(
    filters,
    canRead,
  );

  async function onExport() {
    setExporting(true);
    try {
      await downloadAllocationCsv(filters);
      feedback.success("Allocation CSV downloaded");
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: "Could not export allocation report",
        description: "Check export permission and try again.",
      });
    } finally {
      setExporting(false);
    }
  }

  function clearAllFilters() {
    setSearch("");
    setEventId("");
    setAreaId("");
    setCategoryId("");
    setSubAreaId("");
    setMoreOpen(false);
  }

  if (meLoading) {
    return <div className="page fade-in empty">Loading…</div>;
  }

  if (!canRead) {
    return (
      <div className="page fade-in">
        <h1 className="title">Allocation Report</h1>
        <p className="subtitle">
          You need <code>reports.allocation.read</code> to view this report.
        </p>
      </div>
    );
  }

  const report =
    centreScopeEnabled(centreId, isAllCentres) && !isLoading && !isError
      ? data
      : undefined;
  const summary = report?.summary;
  const allRows = report?.rows ?? [];
  const q = search.trim().toLowerCase();
  const rows = q
    ? allRows.filter((row) => {
        const area = row.sub_area_name ?? row.seva_area_name;
        return (
          row.event_name.toLowerCase().includes(q) ||
          area.toLowerCase().includes(q)
        );
      })
    : allRows;

  return (
    <div className="page fade-in">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} · Reports</div>
          <h1 className="title">Allocation Report</h1>
          <p className="subtitle">
            Required and allocated places by event and seva area.{" "}
            <Link href="/allocation">Edit demand</Link>
          </p>
        </div>
        <Can permission="reports.allocation.export" centreId={centreId}>
          <SimsActionButton
            type="button"
            className="btn btn-ghost"
            onClick={onExport}
            disabled={exporting || !report}
          >
            <Icon name="download" style={{ width: 14, height: 14 }} />
            {exporting ? "Exporting…" : "Download CSV"}
          </SimsActionButton>
        </Can>
      </div>

      <SimsSurface className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="list-toolbar">
          <div className="searchbar list-toolbar-search">
            <Icon name="search" />
            <input
              placeholder="Search event or area…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <select
            className="toolbar-select"
            aria-label="Event"
            value={eventId}
            onChange={(e) => {
              setEventId(e.target.value);
              setCategoryId("");
              setAreaId("");
              setSubAreaId("");
            }}
          >
            <option value="">All events</option>
            {events.map((ev) => (
              <option key={ev.id} value={ev.id}>
                {ev.name}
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
          {report && (
            <span className="muted list-toolbar-results">
              {rows.length.toLocaleString()} results
            </span>
          )}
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
            <Field label="Category">
              <select
                style={inputStyle}
                value={categoryId}
                disabled={!eventTypeId}
                onChange={(e) => {
                  setCategoryId(e.target.value);
                  setAreaId("");
                  setSubAreaId("");
                }}
              >
                <option value="">
                  {eventTypeId ? "All categories" : "Select an event first"}
                </option>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Area">
              <select
                style={inputStyle}
                value={areaId}
                disabled={!categoryId}
                onChange={(e) => {
                  setAreaId(e.target.value);
                  setSubAreaId("");
                }}
              >
                <option value="">
                  {categoryId ? "All areas" : "Select a category first"}
                </option>
                {areas.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Sub-area">
              <select
                style={inputStyle}
                value={subAreaId}
                disabled={!areaId}
                onChange={(e) => setSubAreaId(e.target.value)}
              >
                <option value="">
                  {areaId ? "All sub-areas" : "Select an area first"}
                </option>
                {subAreas.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            </Field>
          </div>
        )}
      </SimsSurface>

      {isError && (
        <SimsSurface
          role="alert"
          className="empty card card-pad"
          style={{ marginBottom: 16 }}
        >
          Could not load report.{" "}
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => refetch()}
          >
            Retry
          </SimsActionButton>
        </SimsSurface>
      )}
      {isLoading && (
        <SimsSurface role="status" className="empty card card-pad">
          Loading report…
        </SimsSurface>
      )}
      {!isLoading && !isError && !report && (
        <SimsSurface className="empty card card-pad">
          Allocation report unavailable for this centre selection.
        </SimsSurface>
      )}
      {report && rows.length === 0 && (
        <SimsSurface className="empty card card-pad">
          {q && allRows.length > 0
            ? "No event or area matches your search."
            : "No active demand rows for the current filters."}
        </SimsSurface>
      )}

      {summary && summary.row_count > 0 && (
        <>
          <p className="muted">
            {allRows.some((r) => r.allocation_source === "tour_planner") &&
              "Planned placements are saved in the Tour EOI planner, not live seva assignments. "}
            {allRows.some((r) => r.allocation_source !== "tour_planner") &&
              "Live seva counts distinct sevadars with active assignments."}
          </p>
          <div
            className="row"
            style={{ gap: 12, flexWrap: "wrap", marginBottom: 16 }}
          >
            <Stat label="Total required" value={summary.required_count} />
            <Stat label="Total allocated" value={summary.allocated} />
            <Stat
              label="Total variance"
              value={
                summary.variance > 0 ? `+${summary.variance}` : summary.variance
              }
              accent={
                summary.variance < 0
                  ? "var(--danger)"
                  : summary.variance > 0
                    ? "var(--warn)"
                    : undefined
              }
            />
            <SimsSurface
              className="card card-pad"
              style={{ flex: 1, minWidth: 0 }}
            >
              <div className="muted" style={{ fontSize: 13, fontWeight: 600 }}>
                Status
              </div>
              <div style={{ marginTop: 10 }}>
                <Badge kind={statusBadgeKind(summary.status)}>
                  {summary.status}
                </Badge>
              </div>
            </SimsSurface>
          </div>

          {rows.length > 0 && (
            <SimsSurface className="card" style={{ overflow: "auto" }}>
              <SimsRecordsTable className="tbl">
                <thead>
                  <tr>
                    <th>Event</th>
                    <th>Area</th>
                    <th>Req.</th>
                    <th>Alloc.</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr
                      key={
                        row.demand_id ?? `${row.event_id}:${row.seva_area_id}`
                      }
                      style={{ cursor: "default" }}
                    >
                      <td style={{ fontWeight: 600 }}>{row.event_name}</td>
                      <td className="faint">
                        {row.sub_area_name ?? row.seva_area_name}
                      </td>
                      <td>{row.required_count}</td>
                      <td>
                        <AllocatedCount row={row} />
                      </td>
                      <td>
                        <Badge kind={statusBadgeKind(row.status)}>
                          {row.status}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </SimsRecordsTable>
            </SimsSurface>
          )}
          <p className="faint" style={{ fontSize: 12, marginTop: 8 }}>
            Summary · {summary.row_count} row
            {summary.row_count === 1 ? "" : "s"}. Text search narrows the list,
            not these totals.
          </p>
        </>
      )}
    </div>
  );
}
