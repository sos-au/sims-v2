"use client";

/**
 * Seva demand planning (Spec 06 / Decision 029) — create, edit, soft-delete.
 * Allocation-gap report lives at /reports/allocation (Spec 10).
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

  const [showAddDemand, setShowAddDemand] = React.useState(false);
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
    return <div className="page fade-in empty">Loading…</div>;
  }

  if (!canRead) {
    return (
      <div className="page fade-in">
        <h1 className="title">Allocation</h1>
        <p className="subtitle">
          You need <code>seva_demand.read</code> to view planned demand.
        </p>
      </div>
    );
  }

  const rows = demandList.data ?? [];

  return (
    <div className="page fade-in">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} · Allocation</div>
          <h1 className="title">Allocation demand</h1>
          <p className="subtitle">
            Plan seva headcount per event and sub-area.{" "}
            <Link href="/reports/allocation">Open allocation report</Link>
          </p>
        </div>
        <Can permission="seva_demand.write">
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => setShowAddDemand((v) => !v)}
          >
            <Icon name="plus" style={{ width: 15, height: 15 }} />
            {showAddDemand ? "Close" : "Add allocation demand"}
          </button>
        </Can>
      </div>

      {showAddDemand && (
        <Can permission="seva_demand.write">
          <form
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
              className="btn btn-primary"
              disabled={createDemand.isPending}
              style={{ height: 38 }}
            >
              {createDemand.isPending ? "Saving…" : "+ Add"}
            </button>
          </form>
        </Can>
      )}

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <span className="muted" style={{ fontSize: 13, fontWeight: 600 }}>
          {rows.length.toLocaleString()} demand row
          {rows.length === 1 ? "" : "s"}
        </span>
      </div>

      {demandList.isError && (
        <div className="empty card card-pad" style={{ marginBottom: 16 }}>
          Could not load demand rows. Please retry.{" "}
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => demandList.refetch()}
          >
            Retry
          </button>
        </div>
      )}

      {demandList.isLoading && (
        <div className="empty card card-pad">Loading demand…</div>
      )}
      {!demandList.isLoading && !demandList.isError && rows.length === 0 && (
        <div className="empty card card-pad">
          No active demand rows for this centre.
        </div>
      )}

      {!demandList.isLoading && rows.length > 0 && (
        <div className="card" style={{ overflow: "auto" }}>
          <table className="tbl">
            <thead>
              <tr>
                <th>Event</th>
                <th>Category</th>
                <th>Area</th>
                <th>Sub-area</th>
                <th>Required</th>
                <th>Notes</th>
                {canWrite && <th style={{ width: 40 }} />}
              </tr>
            </thead>
            <tbody>
              {rows.map((d) => {
                const ev = events.find((e) => e.id === d.event_id);
                const leaf = leaves.find((l) => l.id === d.seva_area_id);
                const editing = editingId === d.id;
                return (
                  <tr key={d.id} style={{ cursor: "default" }}>
                    <td>{ev?.name ?? "Unknown event"}</td>
                    <td>{d.category_name ?? leaf?.categoryName ?? "—"}</td>
                    <td>{d.area_name ?? leaf?.areaName ?? "—"}</td>
                    <td>{d.sub_area_name ?? leaf?.leafName ?? "—"}</td>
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
                        {editing ? (
                          <div className="row" style={{ gap: 6 }}>
                            <button
                              type="button"
                              className="btn btn-primary btn-sm"
                              disabled={updateDemand.isPending}
                              onClick={() => onSaveEdit(d.id)}
                            >
                              Save
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              onClick={cancelEdit}
                            >
                              Cancel
                            </button>
                          </div>
                        ) : (
                          <div className="row" style={{ gap: 6 }}>
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              onClick={() => startEdit(d)}
                            >
                              Edit
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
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
                          </div>
                        )}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
