"use client";

/**
 * Seva demand planning (Spec 06 / Decision 029) — create, edit, soft-delete.
 * Allocation-gap report lives at /reports/allocation (Spec 10).
 */
import * as React from "react";
import Link from "next/link";
import { toast } from "sonner";
import { Can } from "@/components/can";
import { Field, inputStyle } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { useSevaAreaFullTree } from "@/lib/areas-api";
import {
  useCreateSevaDemand,
  useReportEvents,
  useSevaDemandList,
  useSoftDeleteSevaDemand,
  useUpdateSevaDemand,
  type SevaDemandRow,
} from "@/lib/allocation-api";
import { flattenLeaves } from "@/lib/allocation-ui";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

export default function AllocationDemandPage() {
  const { centre, centreId } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("seva_demand.read");
  const canWrite = can("seva_demand.write");

  const { data: events = [] } = useReportEvents(centreId);
  const { data: tree = [] } = useSevaAreaFullTree();
  const leaves = React.useMemo(() => flattenLeaves(tree), [tree]);

  const demandList = useSevaDemandList(canRead ? centreId : null);
  const createDemand = useCreateSevaDemand(centreId);
  const updateDemand = useUpdateSevaDemand(centreId);
  const deleteDemand = useSoftDeleteSevaDemand(centreId);

  const [demandEventId, setDemandEventId] = React.useState("");
  const [demandLeafId, setDemandLeafId] = React.useState("");
  const [demandCount, setDemandCount] = React.useState("0");
  const [demandNotes, setDemandNotes] = React.useState("");

  const [editingId, setEditingId] = React.useState<string | null>(null);
  const [editCount, setEditCount] = React.useState("");
  const [editNotes, setEditNotes] = React.useState("");

  const demandEventTypeId = React.useMemo(
    () => events.find((ev) => ev.id === demandEventId)?.event_type_id ?? null,
    [events, demandEventId],
  );
  const demandLeaves = React.useMemo(() => {
    if (!demandEventTypeId) return leaves;
    return leaves.filter((l) => l.eventTypeId === demandEventTypeId);
  }, [leaves, demandEventTypeId]);

  function startEdit(d: SevaDemandRow) {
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
    if (!demandEventId || !demandLeafId) {
      toast.error("Select event and sub-area");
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

  async function onSaveEdit(demandId: string) {
    const count = Number(editCount);
    if (!Number.isInteger(count) || count < 0) {
      toast.error("Required count must be zero or a positive integer");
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
      toast.success("Demand updated");
      cancelEdit();
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: string } } })
        ?.response?.data?.detail;
      toast.error(detail || "Could not update demand");
    }
  }

  if (meLoading) {
    return <div style={{ padding: 24, color: "var(--muted)" }}>Loading…</div>;
  }

  if (!canRead) {
    return (
      <div style={{ padding: 24 }}>
        <h1 style={{ fontSize: 22, margin: "0 0 8px" }}>Allocation</h1>
        <p style={{ color: "var(--muted)", maxWidth: 480 }}>
          You need <code>seva_demand.read</code> to view planned demand.
        </p>
      </div>
    );
  }

  const rows = demandList.data ?? [];

  return (
    <div style={{ padding: "20px 24px 48px", maxWidth: 1100 }}>
      <div style={{ marginBottom: 18 }}>
        <h1 style={{ fontSize: 22, margin: 0 }}>Allocation</h1>
        <p style={{ margin: "6px 0 0", color: "var(--muted)", fontSize: 13 }}>
          Plan seva headcount per event and leaf area
          {centre ? ` · ${centre.name}` : ""}
          {" · "}
          <Link href="/reports/allocation" style={{ color: "inherit" }}>
            Open allocation report
          </Link>
        </p>
      </div>

      <Can permission="seva_demand.write">
        <form
          onSubmit={onCreateDemand}
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
            gap: 10,
            alignItems: "end",
            marginBottom: 20,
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
          <Field label="Sub-area">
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
            {createDemand.isPending ? "Saving…" : "Add demand"}
          </button>
        </form>
      </Can>

      {demandList.isLoading && (
        <p style={{ color: "var(--muted)", fontSize: 13 }}>Loading demand…</p>
      )}
      {demandList.isError && (
        <p style={{ color: "var(--danger)", fontSize: 13 }}>
          Could not load demand rows. Please retry.{" "}
          <button
            type="button"
            onClick={() => demandList.refetch()}
            style={inputStyle}
          >
            Retry
          </button>
        </p>
      )}
      {!demandList.isLoading && !demandList.isError && rows.length === 0 && (
        <p style={{ color: "var(--muted)", fontSize: 13 }}>
          No active demand rows for this centre.
        </p>
      )}

      {rows.length > 0 && (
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
              <th style={{ padding: "8px 6px" }}>Notes</th>
              {canWrite && <th style={{ padding: "8px 6px" }} />}
            </tr>
          </thead>
          <tbody>
            {rows.map((d) => {
              const ev = events.find((e) => e.id === d.event_id);
              const leaf = leaves.find((l) => l.id === d.seva_area_id);
              const editing = editingId === d.id;
              return (
                <tr
                  key={d.id}
                  style={{ borderBottom: "1px solid var(--line)" }}
                >
                  <td style={{ padding: "8px 6px" }}>
                    {ev?.name ?? d.event_id.slice(0, 8)}
                  </td>
                  <td style={{ padding: "8px 6px" }}>
                    {d.category_name ?? leaf?.categoryName ?? "—"}
                  </td>
                  <td style={{ padding: "8px 6px" }}>
                    {d.area_name ?? leaf?.areaName ?? "—"}
                  </td>
                  <td style={{ padding: "8px 6px" }}>
                    {d.sub_area_name ??
                      leaf?.leafName ??
                      d.seva_area_id.slice(0, 8)}
                  </td>
                  <td style={{ padding: "8px 6px" }}>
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
                  <td style={{ padding: "8px 6px" }}>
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
                    <td style={{ padding: "8px 6px", whiteSpace: "nowrap" }}>
                      {editing ? (
                        <>
                          <button
                            type="button"
                            style={{
                              ...inputStyle,
                              cursor: "pointer",
                              marginRight: 6,
                            }}
                            disabled={updateDemand.isPending}
                            onClick={() => onSaveEdit(d.id)}
                          >
                            Save
                          </button>
                          <button
                            type="button"
                            style={{ ...inputStyle, cursor: "pointer" }}
                            onClick={cancelEdit}
                          >
                            Cancel
                          </button>
                        </>
                      ) : (
                        <>
                          <button
                            type="button"
                            style={{
                              ...inputStyle,
                              cursor: "pointer",
                              marginRight: 6,
                            }}
                            onClick={() => startEdit(d)}
                          >
                            Edit
                          </button>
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
                        </>
                      )}
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
}
