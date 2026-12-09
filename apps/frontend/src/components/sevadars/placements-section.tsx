"use client";

import {
  ActionButton as SimsActionButton,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import { feedback } from "@/lib/feedback";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { Badge, inputStyle } from "@/components/primitives";
import {
  useCreateSevadarPlacement,
  useEligiblePlacementCentres,
  useEndSevadarPlacement,
  useSevadarPlacements,
  type PlacementRecord,
} from "@/lib/sevadar-placements-api";
import { exportPlacementHandoff } from "@/lib/hosted-guests-api";
import { formatDisplayDate } from "@/lib/utils";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";

const PLACEMENT_ROW_COLUMNS = "1.3fr 0.9fr 1fr 1fr 1.4fr 1.4fr";

function formatWhen(value: string | null | undefined): string {
  return formatDisplayDate(value) ?? "—";
}

export function PlacementsSection({
  sevadarId,
  homeCentreId,
  homeCentreName,
}: {
  sevadarId: string;
  homeCentreId: string;
  homeCentreName: string;
}) {
  const { centreId } = useCentre();
  const { canInCentre, can, isNational } = useCurrentUser();
  const canCreatePlacement = isNational && can("sevadar.write");
  const { data, isLoading } = useSevadarPlacements(sevadarId);
  const { data: eligibleCentres = [] } = useEligiblePlacementCentres(
    sevadarId,
    canCreatePlacement,
  );
  const createPlacement = useCreateSevadarPlacement(sevadarId);
  const endPlacement = useEndSevadarPlacement(sevadarId);
  const [adding, setAdding] = React.useState(false);
  const [targetCentreId, setTargetCentreId] = React.useState("");
  const [reason, setReason] = React.useState("");
  const [endRow, setEndRow] = React.useState<PlacementRecord | null>(null);

  const items = data?.items ?? [];
  const activeCentreIds = new Set(
    items.filter((p) => p.status === "ACTIVE").map((p) => p.centre_id),
  );
  const visitingHere = Boolean(
    centreId && centreId !== homeCentreId && activeCentreIds.has(centreId),
  );

  const selectableCentres = eligibleCentres.filter(
    (c) => !activeCentreIds.has(c.id),
  );

  const onCreate = () => {
    if (!targetCentreId) return;
    createPlacement.mutate(
      { centre_id: targetCentreId, reason: reason.trim() || null },
      {
        onSuccess: () => {
          feedback.success("Placement created");
          setAdding(false);
          setTargetCentreId("");
          setReason("");
        },
        onError: (error) =>
          feedback.errorFrom(error, {
            title: "Could not create placement",
            description: "Try again.",
          }),
      },
    );
  };

  const onEnd = (row: PlacementRecord) => {
    setEndRow(row);
  };

  const confirmEnd = async () => {
    if (!endRow) return;
    await endPlacement.mutateAsync(endRow.id);
    feedback.success("Placement ended");
  };

  const onExportHandoff = async (row: PlacementRecord) => {
    try {
      const { packet, filename } = await exportPlacementHandoff(
        sevadarId,
        row.id,
      );
      const blob = new Blob([JSON.stringify({ packet }, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      anchor.click();
      URL.revokeObjectURL(url);
      feedback.success(
        "Handoff packet downloaded — send to ops centre administrator",
      );
    } catch (error) {
      feedback.errorFrom(error, {
        title: "Could not export handoff",
        description: "Try again.",
      });
    }
  };

  const canEnd = (row: PlacementRecord) =>
    row.status === "ACTIVE" &&
    ((isNational && can("sevadar.write")) ||
      canInCentre("sevadar.write", homeCentreId) ||
      canInCentre("sevadar.write", row.centre_id));

  return (
    <SimsSurface className="card card-pad">
      <div
        className="row"
        style={{ justifyContent: "space-between", marginBottom: 6 }}
      >
        <h2 className="sec" style={{ fontSize: 14 }}>
          Placement history
        </h2>
        {canCreatePlacement && selectableCentres.length > 0 && (
          <SimsActionButton
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => setAdding((v) => !v)}
          >
            {adding ? "Cancel" : "+ Add placement"}
          </SimsActionButton>
        )}
      </div>

      <p
        className="faint"
        style={{ fontSize: 12.5, marginTop: 0, marginBottom: 16 }}
      >
        <span>
          Home: {homeCentreName || "—"}
          {visitingHere ? " · Visiting here" : ""}
        </span>
        {
          ". Every cross-centre placement this sevadar has had, most recent first."
        }
      </p>

      {adding && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "1.2fr 1.6fr auto",
            gap: 12,
            alignItems: "end",
            marginBottom: 16,
            padding: 14,
            border: "1px solid var(--line)",
            borderRadius: 8,
          }}
        >
          <label
            style={{ fontSize: 11, fontWeight: 600, color: "var(--ink-faint)" }}
          >
            CENTRE
            <select
              value={targetCentreId}
              onChange={(e) => setTargetCentreId(e.target.value)}
              style={{ ...inputStyle, display: "block", marginTop: 5 }}
            >
              <option value="">Select centre…</option>
              {selectableCentres.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label
            style={{ fontSize: 11, fontWeight: 600, color: "var(--ink-faint)" }}
          >
            NOTE
            <input
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              maxLength={255}
              placeholder="e.g. Master Tour support"
              style={{ ...inputStyle, display: "block", marginTop: 5 }}
            />
          </label>
          <SimsActionButton
            type="button"
            className="btn btn-primary btn-sm"
            disabled={!targetCentreId || createPlacement.isPending}
            onClick={onCreate}
            style={{ whiteSpace: "nowrap" }}
          >
            {createPlacement.isPending ? "Saving…" : "+ Add"}
          </SimsActionButton>
        </div>
      )}

      <div
        style={{
          display: "grid",
          gridTemplateColumns: PLACEMENT_ROW_COLUMNS,
          padding: "10px 0",
          borderBottom: "1px solid var(--line)",
          fontSize: 11,
          fontWeight: 600,
          letterSpacing: "0.4px",
          textTransform: "uppercase",
          color: "var(--ink-faint)",
        }}
      >
        <div>Centre</div>
        <div>Status</div>
        <div>Since</div>
        <div>Until</div>
        <div>Note</div>
        <div></div>
      </div>

      {isLoading ? (
        <p className="faint" style={{ padding: "20px 0", margin: 0 }}>
          Loading placements…
        </p>
      ) : items.length === 0 ? (
        <p
          className="faint"
          style={{ padding: "20px 0", margin: 0, textAlign: "center" }}
        >
          No placements yet.
        </p>
      ) : (
        items.map((row) => (
          <div
            key={row.id}
            style={{
              display: "grid",
              gridTemplateColumns: PLACEMENT_ROW_COLUMNS,
              alignItems: "center",
              gap: 8,
              fontSize: 13,
              padding: "10px 0",
              borderBottom: "1px solid var(--line-soft)",
            }}
          >
            <div style={{ fontWeight: 700 }}>
              {row.centre_name ?? row.centre_id}
            </div>
            <div>
              <Badge kind={row.status === "ACTIVE" ? "ok" : "gray"}>
                {row.status === "ACTIVE" ? "Active" : "Ended"}
              </Badge>
            </div>
            <div className="faint">{formatWhen(row.valid_from)}</div>
            <div className="faint">
              {row.valid_to ? formatWhen(row.valid_to) : "—"}
            </div>
            <div className="faint">{row.reason || "—"}</div>
            <div className="row" style={{ gap: 6, justifyContent: "flex-end" }}>
              {canCreatePlacement && row.status === "ACTIVE" && (
                <SimsActionButton
                  type="button"
                  className="btn btn-sm btn-ghost"
                  onClick={() => onExportHandoff(row)}
                >
                  Export
                </SimsActionButton>
              )}
              {canEnd(row) && (
                <SimsActionButton
                  type="button"
                  className="btn btn-sm btn-ghost"
                  disabled={endPlacement.isPending}
                  onClick={() => onEnd(row)}
                >
                  End
                </SimsActionButton>
              )}
            </div>
          </div>
        ))
      )}
      <ConfirmDialog
        open={endRow !== null}
        onOpenChange={(nextOpen) => {
          if (!nextOpen) setEndRow(null);
        }}
        title="End placement?"
        description={
          endRow
            ? `End the placement at ${endRow.centre_name ?? "this centre"}?`
            : "The active placement will be closed."
        }
        confirmLabel="End placement"
        destructive
        pending={endPlacement.isPending}
        onConfirm={confirmEnd}
      />
    </SimsSurface>
  );
}

/**
 * Compact placements card for the Overview tab — current placement only,
 * plus links that hand off to the full "Placements" tab (`onViewAll`) for
 * adding a placement or browsing history. Mirrors the updated design, which
 * promotes the full list/add-form to its own profile tab.
 */
export function PlacementsSummary({
  sevadarId,
  homeCentreId,
  homeCentreName,
  onViewAll,
}: {
  sevadarId: string;
  homeCentreId: string;
  homeCentreName: string;
  onViewAll: () => void;
}) {
  const { canInCentre, can, isNational } = useCurrentUser();
  const canManage = isNational && can("sevadar.write");
  const { data, isLoading } = useSevadarPlacements(sevadarId);
  const endPlacement = useEndSevadarPlacement(sevadarId);
  const [endOpen, setEndOpen] = React.useState(false);

  const items = data?.items ?? [];
  const current = items.find((p) => p.status === "ACTIVE") ?? null;
  const historyCount = items.filter((p) => p.status !== "ACTIVE").length;

  const canEndCurrent =
    !!current &&
    ((isNational && can("sevadar.write")) ||
      canInCentre("sevadar.write", homeCentreId) ||
      canInCentre("sevadar.write", current.centre_id));

  const onExportHandoff = async () => {
    if (!current) return;
    try {
      const { packet, filename } = await exportPlacementHandoff(
        sevadarId,
        current.id,
      );
      const blob = new Blob([JSON.stringify({ packet }, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      anchor.click();
      URL.revokeObjectURL(url);
      feedback.success(
        "Handoff packet downloaded — send to ops centre administrator",
      );
    } catch (error) {
      feedback.errorFrom(error, {
        title: "Could not export handoff",
        description: "Try again.",
      });
    }
  };

  const onEnd = () => {
    if (current) setEndOpen(true);
  };

  const confirmEnd = async () => {
    if (!current) return;
    await endPlacement.mutateAsync(current.id);
    feedback.success("Placement ended");
  };

  return (
    <SimsSurface className="card card-pad">
      <div
        className="row"
        style={{ justifyContent: "space-between", marginBottom: 10 }}
      >
        <h2 className="sec" style={{ fontSize: 14 }}>
          Placements
        </h2>
        {canManage && (
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={onViewAll}
          >
            Add placement
          </SimsActionButton>
        )}
      </div>

      <p className="faint" style={{ fontSize: 12.5, marginTop: 0 }}>
        Home: {homeCentreName || "—"}
      </p>

      {isLoading ? (
        <p className="faint">Loading placements…</p>
      ) : current ? (
        <div
          style={{
            border: "1px solid var(--line)",
            borderRadius: 8,
            padding: 12,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 10,
          }}
        >
          <div>
            <div style={{ fontWeight: 700, fontSize: 13 }}>
              {current.centre_name ?? current.centre_id}
            </div>
            <div className="faint" style={{ fontSize: 12 }}>
              Active · {formatWhen(current.valid_from)}
              {current.reason ? ` · ${current.reason}` : ""}
            </div>
          </div>
          <div className="row" style={{ gap: 8, flexShrink: 0 }}>
            <SimsActionButton
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={onExportHandoff}
            >
              Export handoff
            </SimsActionButton>
            {canEndCurrent && (
              <SimsActionButton
                type="button"
                className="btn btn-ghost btn-sm"
                disabled={endPlacement.isPending}
                onClick={onEnd}
              >
                End
              </SimsActionButton>
            )}
          </div>
        </div>
      ) : (
        <p className="faint" style={{ fontSize: 12.5 }}>
          No active cross-centre placement.
        </p>
      )}

      {historyCount > 0 && (
        <button
          type="button"
          onClick={onViewAll}
          style={{
            marginTop: 10,
            background: "none",
            border: "none",
            padding: 0,
            fontSize: 12,
            fontWeight: 600,
            color: "var(--indigo)",
            cursor: "pointer",
          }}
        >
          View placement history ({historyCount})
        </button>
      )}
      <ConfirmDialog
        open={endOpen}
        onOpenChange={setEndOpen}
        title="End placement?"
        description={
          current
            ? `End the placement at ${current.centre_name ?? "this centre"}?`
            : "The active placement will be closed."
        }
        confirmLabel="End placement"
        destructive
        pending={endPlacement.isPending}
        onConfirm={confirmEnd}
      />
    </SimsSurface>
  );
}

export function PlacementVisitBadge({
  sevadarId,
  homeCentreId,
}: {
  sevadarId: string;
  homeCentreId: string;
}) {
  const { centreId, centre } = useCentre();
  const { data } = useSevadarPlacements(sevadarId);
  if (!centreId || centreId === homeCentreId) return null;
  const active = data?.items?.some(
    (p) => p.status === "ACTIVE" && p.centre_id === centreId,
  );
  if (!active) return null;
  return (
    <span
      style={{
        fontSize: 12,
        fontWeight: 600,
        padding: "2px 8px",
        borderRadius: 999,
        background: "var(--surface)",
        border: "1px solid var(--line)",
      }}
    >
      Visiting {centre?.name ?? "here"}
    </span>
  );
}
