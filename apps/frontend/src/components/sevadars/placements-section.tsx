"use client";

import * as React from "react";
import { toast } from "sonner";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  useCreateSevadarPlacement,
  useEligiblePlacementCentres,
  useEndSevadarPlacement,
  useSevadarPlacements,
  type PlacementRecord,
} from "@/lib/sevadar-placements-api";
import { exportPlacementHandoff } from "@/lib/hosted-guests-api";

function formatWhen(value: string | null | undefined): string {
  if (!value) return "—";
  try {
    return new Date(value).toLocaleDateString();
  } catch {
    return value;
  }
}

function errDetail(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: string } } })
    ?.response?.data?.detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  return fallback;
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
          toast.success("Placement created");
          setAdding(false);
          setTargetCentreId("");
          setReason("");
        },
        onError: (error) =>
          toast.error(errDetail(error, "Could not create placement")),
      },
    );
  };

  const onEnd = (row: PlacementRecord) => {
    if (!window.confirm(`End placement at ${row.centre_name ?? "centre"}?`)) {
      return;
    }
    endPlacement.mutate(row.id, {
      onSuccess: () => toast.success("Placement ended"),
      onError: (error) =>
        toast.error(errDetail(error, "Could not end placement")),
    });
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
      toast.success(
        "Handoff packet downloaded — send to ops centre administrator",
      );
    } catch (error) {
      toast.error(errDetail(error, "Could not export handoff"));
    }
  };

  const canEnd = (row: PlacementRecord) =>
    row.status === "ACTIVE" &&
    ((isNational && can("sevadar.write")) ||
      canInCentre("sevadar.write", homeCentreId) ||
      canInCentre("sevadar.write", row.centre_id));

  return (
    <div style={{ marginBottom: 22 }}>
      <div
        className="row"
        style={{ justifyContent: "space-between", marginBottom: 11 }}
      >
        <h2 className="sec" style={{ fontSize: 14 }}>
          Placements
        </h2>
        {canCreatePlacement && selectableCentres.length > 0 && (
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => setAdding((v) => !v)}
          >
            {adding ? "Cancel" : "Add placement"}
          </button>
        )}
      </div>

      <p className="faint" style={{ fontSize: 13, marginTop: 0 }}>
        Home: {homeCentreName || "—"}
        {visitingHere ? " · Visiting here" : ""}
      </p>

      {adding && (
        <div
          style={{
            display: "grid",
            gap: 10,
            marginBottom: 14,
            padding: 12,
            border: "1px solid var(--line)",
            borderRadius: 8,
          }}
        >
          <label style={{ fontSize: 13 }}>
            Centre
            <select
              value={targetCentreId}
              onChange={(e) => setTargetCentreId(e.target.value)}
              style={{ display: "block", width: "100%", marginTop: 4 }}
            >
              <option value="">Select centre…</option>
              {selectableCentres.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label style={{ fontSize: 13 }}>
            Reason (optional)
            <input
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              maxLength={255}
              style={{ display: "block", width: "100%", marginTop: 4 }}
            />
          </label>
          <button
            type="button"
            className="btn btn-sm"
            disabled={!targetCentreId || createPlacement.isPending}
            onClick={onCreate}
          >
            {createPlacement.isPending ? "Saving…" : "Create"}
          </button>
        </div>
      )}

      {isLoading ? (
        <p className="faint">Loading placements…</p>
      ) : items.length === 0 ? (
        <p className="faint">No operational placements.</p>
      ) : (
        <div style={{ display: "grid", gap: 8 }}>
          {items.map((row) => (
            <div
              key={row.id}
              className="row"
              style={{
                justifyContent: "space-between",
                gap: 12,
                fontSize: 13,
                padding: "8px 0",
                borderBottom: "1px solid var(--line)",
              }}
            >
              <div>
                <div style={{ fontWeight: 600 }}>
                  {row.centre_name ?? row.centre_id}
                </div>
                <div className="faint">
                  {row.status === "ACTIVE" ? "Active" : "Ended"} ·{" "}
                  {formatWhen(row.valid_from)}
                  {row.valid_to ? ` → ${formatWhen(row.valid_to)}` : ""}
                  {row.reason ? ` · ${row.reason}` : ""}
                </div>
              </div>
              <div className="row" style={{ gap: 8 }}>
                {canCreatePlacement && row.status === "ACTIVE" && (
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    onClick={() => onExportHandoff(row)}
                  >
                    Export handoff
                  </button>
                )}
                {canEnd(row) && (
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    disabled={endPlacement.isPending}
                    onClick={() => onEnd(row)}
                  >
                    End
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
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
