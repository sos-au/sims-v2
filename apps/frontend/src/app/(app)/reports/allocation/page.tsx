"use client";

/**
 * Allocation-gap report (Spec 10 / Decision 029) — read-only Met/Over/Short + CSV.
 * Demand planning lives at /allocation (Spec 06).
 */
import * as React from "react";
import Link from "next/link";
import { toast } from "sonner";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { Badge, Field, Stat, inputStyle } from "@/components/primitives";
import type { BadgeKind } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { useSevaAreaFullTree } from "@/lib/areas-api";
import {
  downloadAllocationCsv,
  useAllocationReport,
  useReportEvents,
} from "@/lib/allocation-api";
import { flattenLeaves } from "@/lib/allocation-ui";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

function statusBadgeKind(status: string): BadgeKind {
  if (status === "Met") return "ok";
  if (status.startsWith("Over")) return "warn";
  if (status.startsWith("Short")) return "danger";
  return "gray";
}

export default function AllocationReportPage() {
  const { centre, centreId } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("reports.allocation.read");

  const [eventId, setEventId] = React.useState("");
  const [categoryId, setCategoryId] = React.useState("");
  const [areaId, setAreaId] = React.useState("");
  const [subAreaId, setSubAreaId] = React.useState("");
  const [exporting, setExporting] = React.useState(false);
  const { data: events = [] } = useReportEvents(centreId);
  const { data: tree = [] } = useSevaAreaFullTree();
  const eventTypeId = React.useMemo(
    () => events.find((event) => event.id === eventId)?.event_type_id ?? null,
    [events, eventId],
  );
  const eventTree = React.useMemo(
    () =>
      eventTypeId
        ? tree.filter((category) => category.event_type_id === eventTypeId)
        : tree,
    [eventTypeId, tree],
  );

  const filters = {
    centreId,
    eventId: eventId || null,
    categoryId: categoryId || null,
    areaId: areaId || null,
    subAreaId: subAreaId || null,
  };

  const { data, isLoading, isError, refetch } = useAllocationReport(
    filters,
    canRead,
  );
  const leaves = React.useMemo(() => flattenLeaves(eventTree), [eventTree]);
  const areas = React.useMemo(() => {
    if (!categoryId) return eventTree.flatMap((c) => c.children ?? []);
    return eventTree.find((c) => c.id === categoryId)?.children ?? [];
  }, [eventTree, categoryId]);

  async function onExport() {
    setExporting(true);
    try {
      await downloadAllocationCsv(filters);
      toast.success("Allocation CSV downloaded");
    } catch {
      toast.error("Export failed — check export permission");
    } finally {
      setExporting(false);
    }
  }

  if (meLoading) {
    return <div className="page fade-in empty">Loading…</div>;
  }

  if (!canRead) {
    return (
      <div className="page fade-in">
        <h1 className="title">Allocation report</h1>
        <p className="subtitle">
          You need <code>reports.allocation.read</code> to view this report.
        </p>
      </div>
    );
  }

  const summary = data?.summary;
  const rows = data?.rows ?? [];

  return (
    <div className="page fade-in">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} · Reports</div>
          <h1 className="title">Allocation report</h1>
          <p className="subtitle">
            Demand versus distinct active sevadars.{" "}
            <Link href="/allocation">Edit demand</Link>
          </p>
        </div>
        <Can permission="reports.allocation.export" centreId={centreId}>
          <button
            type="button"
            className="btn btn-soft"
            onClick={onExport}
            disabled={exporting || isLoading}
          >
            <Icon name="download" style={{ width: 14, height: 14 }} />
            {exporting ? "Exporting…" : "Export CSV"}
          </button>
        </Can>
      </div>

      <div
        className="card card-pad"
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
          gap: 12,
          marginBottom: 16,
        }}
      >
        <Field label="Event">
          <select
            style={inputStyle}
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
        </Field>
        <Field label="Category">
          <select
            style={inputStyle}
            value={categoryId}
            onChange={(e) => {
              setCategoryId(e.target.value);
              setAreaId("");
              setSubAreaId("");
            }}
          >
            <option value="">All categories</option>
            {eventTree.map((c) => (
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
            onChange={(e) => {
              setAreaId(e.target.value);
              setSubAreaId("");
            }}
          >
            <option value="">All areas</option>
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
            onChange={(e) => setSubAreaId(e.target.value)}
          >
            <option value="">All sub-areas</option>
            {leaves
              .filter((l) => {
                if (areaId && l.areaId !== areaId) return false;
                if (categoryId && l.categoryId !== categoryId) return false;
                return true;
              })
              .map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
          </select>
        </Field>
      </div>

      {isError && (
        <div className="empty card card-pad" style={{ marginBottom: 16 }}>
          Could not load report.{" "}
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => refetch()}
          >
            Retry
          </button>
        </div>
      )}
      {isLoading && <div className="empty card card-pad">Loading report…</div>}
      {!isLoading && !isError && rows.length === 0 && (
        <div className="empty card card-pad">
          No active demand rows for the current filters.
        </div>
      )}

      {summary && (
        <>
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
            <div className="card card-pad" style={{ flex: 1, minWidth: 0 }}>
              <div className="muted" style={{ fontSize: 13, fontWeight: 600 }}>
                Status
              </div>
              <div style={{ marginTop: 10 }}>
                <Badge kind={statusBadgeKind(summary.status)}>
                  {summary.status}
                </Badge>
              </div>
            </div>
          </div>

          <div className="card" style={{ overflow: "auto" }}>
            <table className="tbl">
              <thead>
                <tr>
                  <th>Event</th>
                  <th>Category</th>
                  <th>Area</th>
                  <th>Sub-area</th>
                  <th>Required</th>
                  <th>Allocated</th>
                  <th>Variance</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr
                    key={`${row.event_id}:${row.seva_area_id}`}
                    style={{ cursor: "default" }}
                  >
                    <td>{row.event_name}</td>
                    <td>{row.category_name ?? "—"}</td>
                    <td>{row.area_name ?? "—"}</td>
                    <td>{row.sub_area_name ?? row.seva_area_name}</td>
                    <td>{row.required_count}</td>
                    <td>{row.allocated}</td>
                    <td>{row.variance}</td>
                    <td>
                      <Badge kind={statusBadgeKind(row.status)}>
                        {row.status}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr style={{ cursor: "default" }}>
                  <td
                    colSpan={4}
                    style={{
                      fontWeight: 700,
                      borderTop: "2px solid var(--line)",
                    }}
                  >
                    TOTAL
                  </td>
                  <td
                    style={{
                      fontWeight: 700,
                      borderTop: "2px solid var(--line)",
                    }}
                  >
                    {summary.required_count}
                  </td>
                  <td
                    style={{
                      fontWeight: 700,
                      borderTop: "2px solid var(--line)",
                    }}
                  >
                    {summary.allocated}
                  </td>
                  <td
                    style={{
                      fontWeight: 700,
                      borderTop: "2px solid var(--line)",
                    }}
                  >
                    {summary.variance}
                  </td>
                  <td style={{ borderTop: "2px solid var(--line)" }}>
                    <Badge kind={statusBadgeKind(summary.status)}>
                      {summary.status}
                    </Badge>
                  </td>
                </tr>
              </tfoot>
            </table>
          </div>
          <p className="faint" style={{ fontSize: 12, marginTop: 8 }}>
            Summary · {summary.row_count} row
            {summary.row_count === 1 ? "" : "s"} (filters apply before totals)
          </p>
        </>
      )}
    </div>
  );
}
