"use client";

/**
 * Allocation-gap report — demand vs distinct ACTIVE seva assignments.
 * Demand entry is a separate panel (Spec 06 write / Spec 10 read).
 */
import * as React from "react";
import { toast } from "sonner";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { Field, inputStyle } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { useSevaAreaFullTree } from "@/lib/areas-api";
import {
  downloadAllocationCsv,
  useAllocationReport,
  useCreateSevaDemand,
  useReportEvents,
  useSevaDemandList,
  useSoftDeleteSevaDemand,
} from "@/lib/allocation-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import type { SevaAreaNode } from "@/lib/api-types";

function statusTone(status: string): React.CSSProperties {
  if (status === "Met") return { color: "var(--ok, #1a7f37)" };
  if (status.startsWith("Over")) return { color: "var(--warn, #9a6700)" };
  if (status.startsWith("Short")) return { color: "var(--danger, #cf222e)" };
  return {};
}

function flattenLeaves(
  nodes: SevaAreaNode[],
  parent?: SevaAreaNode,
  grand?: SevaAreaNode,
): {
  id: string;
  label: string;
  categoryId: string | null;
  areaId: string | null;
  eventTypeId: string | null;
  depth: number;
}[] {
  const out: {
    id: string;
    label: string;
    categoryId: string | null;
    areaId: string | null;
    eventTypeId: string | null;
    depth: number;
  }[] = [];
  for (const n of nodes) {
    if (n.children?.length) {
      out.push(...flattenLeaves(n.children, n, parent));
    } else {
      const categoryId =
        n.depth === 0 ? n.id : parent?.depth === 0 ? parent.id : grand?.id ?? null;
      const areaId =
        n.depth === 1 ? n.id : parent?.depth === 1 ? parent.id : null;
      const label = [grand?.name, parent?.name, n.name]
        .filter(Boolean)
        .filter((v, i, a) => a.indexOf(v) === i)
        .join(" · ");
      out.push({
        id: n.id,
        label,
        categoryId,
        areaId,
        eventTypeId: n.event_type_id,
        depth: n.depth,
      });
    }
  }
  return out;
}

export default function ReportsPage() {
  const { centre, centreId } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("reports.allocation.read");
  const canWriteDemand = can("seva_demand.write");

  const [eventId, setEventId] = React.useState("");
  const [categoryId, setCategoryId] = React.useState("");
  const [areaId, setAreaId] = React.useState("");
  const [subAreaId, setSubAreaId] = React.useState("");
  const [exporting, setExporting] = React.useState(false);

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
  const { data: events = [] } = useReportEvents(centreId);
  const { data: tree = [] } = useSevaAreaFullTree();
  const leaves = React.useMemo(() => flattenLeaves(tree), [tree]);
  const areas = React.useMemo(() => {
    if (!categoryId) {
      return tree.flatMap((c) => c.children ?? []);
    }
    const cat = tree.find((c) => c.id === categoryId);
    return cat?.children ?? [];
  }, [tree, categoryId]);

  const demandList = useSevaDemandList(canWriteDemand ? centreId : null);
  const createDemand = useCreateSevaDemand(centreId);
  const deleteDemand = useSoftDeleteSevaDemand(centreId);
  const [demandEventId, setDemandEventId] = React.useState("");
  const [demandLeafId, setDemandLeafId] = React.useState("");
  const [demandCount, setDemandCount] = React.useState("0");
  const [demandNotes, setDemandNotes] = React.useState("");

  const demandEventTypeId = React.useMemo(
    () => events.find((ev) => ev.id === demandEventId)?.event_type_id ?? null,
    [events, demandEventId],
  );
  const demandLeaves = React.useMemo(() => {
    if (!demandEventTypeId) return leaves;
    return leaves.filter((l) => l.eventTypeId === demandEventTypeId);
  }, [leaves, demandEventTypeId]);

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

  async function onCreateDemand(e: React.FormEvent) {
    e.preventDefault();
    if (!demandEventId || !demandLeafId) {
      toast.error("Select event and leaf area");
      return;
    }
    const count = Number(demandCount);
    if (!Number.isInteger(count) || count < 0) {
      toast.error("Required count must be zero or a positive integer");
      return;
    }
    try {
      await createDemand.mutateAsync({
        event_id: demandEventId,
        seva_area_id: demandLeafId,
        required_count: count,
        notes: demandNotes.trim() || null,
      });
      toast.success("Demand saved");
      setDemandCount("0");
      setDemandNotes("");
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: string } } })
        ?.response?.data?.detail;
      toast.error(detail || "Could not save demand");
    }
  }

  if (meLoading) {
    return (
      <div style={{ padding: 24, color: "var(--muted)" }}>Loading…</div>
    );
  }

  if (!canRead) {
    return (
      <div style={{ padding: 24 }}>
        <h1 style={{ fontSize: 22, margin: "0 0 8px" }}>Allocation</h1>
        <p style={{ color: "var(--muted)", maxWidth: 480 }}>
          You need <code>reports.allocation.read</code> to view the allocation-gap
          report.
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
          <h1 style={{ fontSize: 22, margin: 0 }}>Allocation</h1>
          <p style={{ margin: "6px 0 0", color: "var(--muted)", fontSize: 13 }}>
            Planned demand versus distinct active sevadars
            {centre ? ` · ${centre.name}` : ""}
          </p>
        </div>
        <Can permission="reports.allocation.export">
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
            onChange={(e) => setEventId(e.target.value)}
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
            {tree.map((c) => (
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

      {summary && (
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 18,
            marginBottom: 14,
            fontSize: 13,
          }}
        >
          <span>
            Rows <strong>{summary.row_count}</strong>
          </span>
          <span>
            Required <strong>{summary.required_count}</strong>
          </span>
          <span>
            Allocated <strong>{summary.allocated}</strong>
          </span>
          <span>
            Variance <strong>{summary.variance}</strong>
          </span>
          <span style={statusTone(summary.status)}>
            Status <strong>{summary.status}</strong>
          </span>
        </div>
      )}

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

      {rows.length > 0 && (
        <div style={{ overflowX: "auto", marginBottom: 28 }}>
          <table
            style={{
              width: "100%",
              borderCollapse: "collapse",
              fontSize: 13,
            }}
          >
            <thead>
              <tr style={{ textAlign: "left", borderBottom: "1px solid var(--line)" }}>
                <th style={{ padding: "8px 6px" }}>Event</th>
                <th style={{ padding: "8px 6px" }}>Area</th>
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
                  <td style={{ padding: "8px 6px" }}>{row.seva_area_name}</td>
                  <td style={{ padding: "8px 6px" }}>{row.required_count}</td>
                  <td style={{ padding: "8px 6px" }}>{row.allocated}</td>
                  <td style={{ padding: "8px 6px" }}>{row.variance}</td>
                  <td style={{ padding: "8px 6px", ...statusTone(row.status) }}>
                    {row.status}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Can permission="seva_demand.write">
        <section
          style={{
            borderTop: "1px solid var(--line)",
            paddingTop: 20,
            marginTop: 8,
          }}
        >
          <h2 style={{ fontSize: 16, margin: "0 0 6px" }}>Seva demand</h2>
          <p style={{ margin: "0 0 14px", color: "var(--muted)", fontSize: 13 }}>
            Set planned headcount per event and leaf area. Saving demand never
            creates or changes seva assignments.
          </p>
          <form
            onSubmit={onCreateDemand}
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
              gap: 10,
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
                  setDemandLeafId("");
                }}
                required
              >
                <option value="">Select…</option>
                {events.map((ev) => (
                  <option key={ev.id} value={ev.id}>
                    {ev.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Leaf area">
              <select
                style={inputStyle}
                value={demandLeafId}
                onChange={(e) => setDemandLeafId(e.target.value)}
                required
              >
                <option value="">Select…</option>
                {demandLeaves.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.label}
                  </option>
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
            <button
              type="submit"
              disabled={createDemand.isPending}
              style={{
                ...inputStyle,
                cursor: "pointer",
                height: 34,
                background: "var(--ink)",
                color: "var(--surface)",
                border: "none",
              }}
            >
              {createDemand.isPending ? "Saving…" : "Save demand"}
            </button>
          </form>

          {(demandList.data ?? []).length > 0 && (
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
                  <th style={{ padding: "8px 6px" }}>Area</th>
                  <th style={{ padding: "8px 6px" }}>Required</th>
                  <th style={{ padding: "8px 6px" }}>Notes</th>
                  <th style={{ padding: "8px 6px" }} />
                </tr>
              </thead>
              <tbody>
                {(demandList.data ?? []).map((d) => {
                  const ev = events.find((e) => e.id === d.event_id);
                  const leaf = leaves.find((l) => l.id === d.seva_area_id);
                  return (
                    <tr
                      key={d.id}
                      style={{ borderBottom: "1px solid var(--line)" }}
                    >
                      <td style={{ padding: "8px 6px" }}>
                        {ev?.name ?? d.event_id.slice(0, 8)}
                      </td>
                      <td style={{ padding: "8px 6px" }}>
                        {leaf?.label ?? d.seva_area_id.slice(0, 8)}
                      </td>
                      <td style={{ padding: "8px 6px" }}>{d.required_count}</td>
                      <td style={{ padding: "8px 6px" }}>{d.notes ?? "—"}</td>
                      <td style={{ padding: "8px 6px" }}>
                        <button
                          type="button"
                          style={{ ...inputStyle, cursor: "pointer" }}
                          disabled={deleteDemand.isPending}
                          onClick={async () => {
                            try {
                              await deleteDemand.mutateAsync(d.id);
                              toast.success("Demand removed");
                            } catch {
                              toast.error("Could not remove demand");
                            }
                          }}
                        >
                          Remove
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </section>
      </Can>
    </div>
  );
}
