"use client";

/**
 * Assign a bulk-selected set of waitlist entries straight into an open rotation
 * cycle — picks a DRAFT/IN_REVIEW cycle in this centre, then calls the same
 * intake-waitlist endpoint the rotation board's "Bring in from waitlist" modal
 * uses (hand-pick mode, with the pre-selected entry ids).
 */
import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import * as React from "react";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { fullName, inputStyle } from "@/components/primitives";
import { useRotationCycles, useIntakeWaitlist } from "@/lib/rotation-api";
import { useSevaAreaOptions } from "@/lib/areas-api";
import type { WaitlistEntry } from "@/lib/api-types";

const OPEN_STATUSES = new Set(["DRAFT", "IN_REVIEW"]);
const ROLE_OPTIONS = [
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

export function AssignToRotationModal({
  open,
  onOpenChange,
  centreId,
  entryIds,
  knownEntries,
  onAssigned,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  centreId: string | null;
  /** All selected entry ids — the submission source of truth (may span pages). */
  entryIds: string[];
  /** Whichever selected entries happen to be loaded right now (e.g. current page) —
   * used only to enrich the already-allocated warning below; submission always uses
   * the full `entryIds`, so a selection made on another page is never dropped. */
  knownEntries: WaitlistEntry[];
  /** Called after a successful assignment (e.g. to clear the caller page's selection). */
  onAssigned: () => void;
}) {
  const [cycleId, setCycleId] = React.useState("");
  const [areaId, setAreaId] = React.useState("");
  const [role, setRole] = React.useState("");
  const { data: cycles = [], isLoading } = useRotationCycles(
    open ? centreId : null,
  );
  const openCycles = cycles.filter((c) => OPEN_STATUSES.has(c.status));
  // Rotations are Satsang-category only today (matches the board's own area picker).
  const areaOptions = useSevaAreaOptions("Satsang", centreId);
  const intake = useIntakeWaitlist();

  const idSet = new Set(entryIds);
  const alreadyAllocated = knownEntries.filter(
    (e) => idSet.has(e.id) && e.allocation,
  );

  const reset = () => {
    setCycleId("");
    setAreaId("");
    setRole("");
  };

  const onSubmit = () => {
    if (!cycleId || entryIds.length === 0 || intake.isPending) return;
    intake.mutate(
      {
        cycleId,
        waitlist_entry_ids: entryIds,
        proposed_seva_area_id: areaId || undefined,
        proposed_role: role || undefined,
      },
      {
        onSuccess: (r) => {
          feedback.success(r.message);
          onOpenChange(false);
          reset();
          onAssigned();
        },
        onError: (e) =>
          feedback.errorFrom(e, {
            title: "Could not assign to that rotation",
            description: "Try again.",
          }),
      },
    );
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(v) => {
        onOpenChange(v);
        if (!v) reset();
      }}
    >
      <DialogContent
        showCloseButton={false}
        className="p-0 sm:max-w-[480px] overflow-hidden gap-0"
      >
        <div
          className="card-pad"
          style={{ borderBottom: "1px solid var(--line)" }}
        >
          <div className="row" style={{ justifyContent: "space-between" }}>
            <div>
              <h2 className="sec" style={{ fontSize: 17 }}>
                Assign to rotation
              </h2>
              <div className="sec-sub" style={{ marginTop: 3 }}>
                {entryIds.length} selected — each becomes a NEW proposal in the
                cycle you pick.
              </div>
            </div>
            <button className="icon-btn" onClick={() => onOpenChange(false)}>
              <Icon name="x" />
            </button>
          </div>
        </div>

        <div
          className="card-pad"
          style={{ maxHeight: "55vh", overflowY: "auto" }}
        >
          {alreadyAllocated.length > 0 && (
            <div
              className="row"
              style={{
                gap: 8,
                padding: "10px 12px",
                marginBottom: 14,
                borderRadius: 9,
                background: "oklch(0.97 0.05 85)",
                border: "1px solid oklch(0.8 0.12 75)",
                alignItems: "flex-start",
              }}
            >
              <Icon
                name="warning"
                style={{
                  width: 15,
                  height: 15,
                  flexShrink: 0,
                  marginTop: 2,
                  color: "oklch(0.55 0.15 60)",
                }}
              />
              <div style={{ fontSize: 12.5, color: "var(--ink)" }}>
                <b>{alreadyAllocated.length}</b>{" "}
                {alreadyAllocated.length === 1 ? "is" : "are"} already in a
                rotation:{" "}
                {alreadyAllocated
                  .map(
                    (e) =>
                      `${fullName(e.first_name, e.last_name)} (${e.allocation?.cycle_name})`,
                  )
                  .join(", ")}
                . Assigning again will add another proposal for them in the
                cycle you pick below.
              </div>
            </div>
          )}
          {isLoading ? (
            <p className="faint" style={{ fontSize: 13, margin: 0 }}>
              Loading rotations…
            </p>
          ) : openCycles.length === 0 ? (
            <p className="faint" style={{ fontSize: 13, margin: 0 }}>
              No open rotation cycles (DRAFT or IN_REVIEW) for this centre.
            </p>
          ) : (
            <div className="col" style={{ gap: 8 }}>
              {openCycles.map((c) => (
                <label
                  key={c.id}
                  className="row"
                  style={{
                    gap: 10,
                    padding: "11px 14px",
                    border:
                      "1px solid " +
                      (cycleId === c.id ? "var(--indigo)" : "var(--line)"),
                    borderRadius: 10,
                    background:
                      cycleId === c.id
                        ? "var(--indigo-tint2)"
                        : "var(--surface-2)",
                    cursor: "pointer",
                  }}
                >
                  <input
                    type="radio"
                    name="target-cycle"
                    checked={cycleId === c.id}
                    onChange={() => setCycleId(c.id)}
                    style={{ accentColor: "var(--indigo-600)" }}
                  />
                  <div className="grow" style={{ flex: 1, minWidth: 0 }}>
                    <div
                      style={{
                        fontWeight: 700,
                        fontSize: 13.5,
                        color: "var(--ink)",
                      }}
                    >
                      {c.name}
                    </div>
                    <div className="faint" style={{ fontSize: 12 }}>
                      {c.status} · {c.total_proposals} proposals
                    </div>
                  </div>
                </label>
              ))}
            </div>
          )}

          {cycleId && (
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "1fr 1fr",
                gap: 12,
                marginTop: 16,
              }}
            >
              <label className="col" style={{ gap: 6 }}>
                <span
                  style={{
                    fontSize: 12.5,
                    fontWeight: 700,
                    color: "var(--ink-soft)",
                  }}
                >
                  Seva area{" "}
                  <span className="faint" style={{ fontWeight: 400 }}>
                    (optional)
                  </span>
                </span>
                <select
                  style={inputStyle}
                  value={areaId}
                  onChange={(e) => setAreaId(e.target.value)}
                >
                  <option value="">Choose area…</option>
                  {areaOptions.map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="col" style={{ gap: 6 }}>
                <span
                  style={{
                    fontSize: 12.5,
                    fontWeight: 700,
                    color: "var(--ink-soft)",
                  }}
                >
                  Role{" "}
                  <span className="faint" style={{ fontWeight: 400 }}>
                    (optional)
                  </span>
                </span>
                <select
                  style={inputStyle}
                  value={role}
                  onChange={(e) => setRole(e.target.value)}
                >
                  <option value="">Choose role…</option>
                  {ROLE_OPTIONS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </label>
              <p
                className="faint"
                style={{ fontSize: 11.5, margin: 0, gridColumn: "1 / -1" }}
              >
                Left blank, either can be set per-person on the board
                afterwards.
              </p>
            </div>
          )}
        </div>

        <div
          className="card-pad"
          style={{ borderTop: "1px solid var(--line)" }}
        >
          <div className="row" style={{ justifyContent: "flex-end", gap: 10 }}>
            <SimsActionButton
              className="btn btn-ghost"
              onClick={() => onOpenChange(false)}
            >
              Cancel
            </SimsActionButton>
            <SimsActionButton
              className="btn btn-primary"
              disabled={!cycleId || intake.isPending}
              onClick={onSubmit}
            >
              {intake.isPending ? "Assigning…" : `Assign ${entryIds.length}`}{" "}
              <Icon name="chevRight" />
            </SimsActionButton>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
