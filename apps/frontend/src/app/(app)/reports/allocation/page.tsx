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
import { Field, inputStyle } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { useSevaAreaFullTree } from "@/lib/areas-api";
import {
  downloadAllocationCsv,
  useAllocationReport,
  useReportEvents,
} from "@/lib/allocation-api";
import { flattenLeaves, statusTone } from "@/lib/allocation-ui";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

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
    return <div style={{ padding: 24, color: "var(--muted)" }}>Loading…</div>;
  }

  if (!canRead) {
    return (
      <div style={{ padding: 24 }}>
        <h1 style={{ fontSize: 22, margin: "0 0 8px" }}>Allocation report</h1>
        <p style={{ color: "var(--muted)", maxWidth: 480 }}>
          You need <code>reports.allocation.read</code> to view this report.
        </p>
      </div>
    );
  }

  const summary = data?.summary;
  const rows = data?.rows ?? [];

  return (
    <div style={{ padding: "20px 24px 48px", maxWidth: 1100 }}>
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "space-between",
          gap: 16,
          marginBottom: 18,
        }}
      >
        <div>
          <h1 style={{ fontSize: 22, margin: 0 }}>Allocation report</h1>
          <p style={{ margin: "6px 0 0", color: "var(--muted)", fontSize: 13 }}>
            Demand versus distinct active sevadars
            {centre ? ` · ${centre.name}` : ""}
            {" · "}
            <Link href="/allocation" style={{ color: "inherit" }}>
              Edit demand
            </Link>
          </p>
        </div>
        <Can permission="reports.allocation.export" centreId={centreId}>
          <button
            type="button"
            onClick={onExport}
            disabled={exporting || isLoading}
            style={{
              ...inputStyle,
              display: "inline-flex",
              alignItems: "center",
              gap: 8,
              cursor: "pointer",
              height: 36,
            }}
          >
            <Icon name="download" style={{ width: 14, height: 14 }} />
            {exporting ? "Exporting…" : "Export CSV"}
          </button>
        </Can>
      </div>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
          gap: 10,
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

      {isLoading && (
        <p style={{ color: "var(--muted)", fontSize: 13 }}>Loading report…</p>
      )}
      {isError && (
        <p style={{ color: "var(--danger)", fontSize: 13 }}>
          Could not load report.{" "}
          <button type="button" onClick={() => refetch()} style={inputStyle}>
            Retry
          </button>
        </p>
      )}
      {!isLoading && !isError && rows.length === 0 && (
        <p style={{ color: "var(--muted)", fontSize: 13 }}>
          No active demand rows for the current filters.
        </p>
      )}

      {summary && (
        <div style={{ overflowX: "auto", marginBottom: 28 }}>
          <table
            style={{
              width: "100%",
              borderCollapse: "collapse",
              fontSize: 13,
            }}
          >
            <thead>
              <tr
                style={{
                  textAlign: "left",
                  borderBottom: "1px solid var(--line)",
                }}
              >
                <th style={{ padding: "8px 6px" }}>Event</th>
                <th style={{ padding: "8px 6px" }}>Category</th>
                <th style={{ padding: "8px 6px" }}>Area</th>
                <th style={{ padding: "8px 6px" }}>Sub-area</th>
                <th style={{ padding: "8px 6px" }}>Required</th>
                <th style={{ padding: "8px 6px" }}>Allocated</th>
                <th style={{ padding: "8px 6px" }}>Variance</th>
                <th style={{ padding: "8px 6px" }}>Status</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr
                  key={`${row.event_id}:${row.seva_area_id}`}
                  style={{ borderBottom: "1px solid var(--line)" }}
                >
                  <td style={{ padding: "8px 6px" }}>{row.event_name}</td>
                  <td style={{ padding: "8px 6px" }}>
                    {row.category_name ?? "—"}
                  </td>
                  <td style={{ padding: "8px 6px" }}>{row.area_name ?? "—"}</td>
                  <td style={{ padding: "8px 6px" }}>
                    {row.sub_area_name ?? row.seva_area_name}
                  </td>
                  <td style={{ padding: "8px 6px" }}>{row.required_count}</td>
                  <td style={{ padding: "8px 6px" }}>{row.allocated}</td>
                  <td style={{ padding: "8px 6px" }}>{row.variance}</td>
                  <td style={{ padding: "8px 6px", ...statusTone(row.status) }}>
                    {row.status}
                  </td>
                </tr>
              ))}
            </tbody>
            {/* v1 parity: Summary TOTAL under the result list */}
            <tfoot>
              <tr
                style={{
                  borderTop: "2px solid var(--line)",
                  fontWeight: 600,
                  background: "var(--surface-2, transparent)",
                }}
              >
                <td style={{ padding: "10px 6px" }} colSpan={4}>
                  TOTAL
                </td>
                <td style={{ padding: "10px 6px" }}>
                  {summary.required_count}
                </td>
                <td style={{ padding: "10px 6px" }}>{summary.allocated}</td>
                <td style={{ padding: "10px 6px" }}>{summary.variance}</td>
                <td
                  style={{
                    padding: "10px 6px",
                    ...statusTone(summary.status),
                  }}
                >
                  {summary.status}
                </td>
              </tr>
            </tfoot>
          </table>
          <p style={{ margin: "8px 0 0", color: "var(--muted)", fontSize: 12 }}>
            Summary · {summary.row_count} row
            {summary.row_count === 1 ? "" : "s"} (filters apply before totals)
          </p>
        </div>
      )}
    </div>
  );
}
