import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import { useState } from "react";
import { Field, inputStyle } from "@/components/primitives";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { normalizeApiError, type UserFeedbackError } from "@/lib/api-error";
import type {
  TourAllocationBulkRemove,
  TourAllocationWorkspace,
} from "@/lib/api-types";

type Placement = TourAllocationWorkspace["assignments"][number];
type Area = { id: string; label: string; placements: Placement[] };
type Review = { count: number; hidden: number; areas: Area[] };

export function BulkDeallocation({
  selected,
  bySubmission,
  hidden = 0,
  pending,
  onRemove,
}: {
  selected: string[];
  bySubmission: Map<string, Placement[]>;
  hidden?: number;
  pending: boolean;
  onRemove: (body: TourAllocationBulkRemove) => Promise<void>;
}) {
  const [review, setReview] = useState<Review | null>(null);
  const [areaId, setAreaId] = useState("");
  const [error, setError] = useState<UserFeedbackError | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const busy = pending || submitting;
  const area = review?.areas.find((option) => option.id === areaId);
  const count = area?.placements.length ?? 0;

  function open() {
    // Freeze exactly the assignments and versions the planner is about to review.
    const groups = new Map<string, Area>();
    const seen = new Set<string>();
    for (const id of selected) {
      for (const p of bySubmission.get(id) ?? []) {
        if (seen.has(p.id)) continue;
        seen.add(p.id);
        const group = groups.get(p.target_id);
        if (group) group.placements.push(p);
        else
          groups.set(p.target_id, {
            id: p.target_id,
            label: p.target_label,
            placements: [p],
          });
      }
    }
    const areas = [...groups.values()].sort((a, b) =>
      a.label.localeCompare(b.label),
    );
    setAreaId(areas.length === 1 ? areas[0].id : "");
    setError(null);
    setReview({ count: selected.length, hidden, areas });
  }

  async function confirm() {
    if (!area || busy || error) return;
    setSubmitting(true);
    try {
      await onRemove({
        target_id: area.id,
        assignments: area.placements.map(({ id, version }) => ({
          id,
          version,
        })),
      });
      setReview(null);
    } catch (err) {
      setError(
        normalizeApiError(err, {
          title: "Could not deallocate the selection",
          description:
            "Close this dialog and review the updated roster before trying again.",
        }),
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <>
      <SimsActionButton
        type="button"
        className="btn btn-ghost btn-sm"
        aria-haspopup="dialog"
        disabled={busy || !selected.some((id) => bySubmission.get(id)?.length)}
        onClick={open}
      >
        Deallocate selected
      </SimsActionButton>
      {review && (
        <Dialog
          open
          onOpenChange={(next) => {
            if (!next && !busy) setReview(null);
          }}
        >
          <DialogContent showCloseButton={!busy}>
            <DialogHeader>
              <DialogTitle>Deallocate selected people</DialogTitle>
              <DialogDescription>
                Remove saved allocations from one area of this event. Other
                areas, EOIs and any published event seva stay unchanged.
              </DialogDescription>
            </DialogHeader>
            <Field label="Seva area to remove">
              <select
                style={inputStyle}
                value={areaId}
                disabled={busy || !!error}
                onChange={(e) => setAreaId(e.target.value)}
              >
                <option value="">Choose an area</option>
                {review.areas.map((option) => (
                  <option key={option.id} value={option.id}>
                    {option.label}
                  </option>
                ))}
              </select>
            </Field>
            {area && (
              <div aria-live="polite">
                <p>
                  {count} of {review.count} selected{" "}
                  {review.count === 1 ? "person has" : "people have"} an
                  allocation in this area.
                </p>
                <ul
                  aria-label="Allocations to remove"
                  className="max-h-40 overflow-y-auto"
                >
                  {area.placements.map((p) => (
                    <li key={p.id}>{p.display_name}</li>
                  ))}
                </ul>
              </div>
            )}
            {review.hidden > 0 && (
              <p>
                {review.hidden} selected{" "}
                {review.hidden === 1 ? "person is" : "people are"} hidden by the
                current roster filters.
              </p>
            )}
            {error && (
              <InlineFeedback
                variant="error"
                title={error.title}
                description={error.description}
                fieldErrors={error.fieldErrors}
              />
            )}
            <DialogFooter>
              <Button
                variant="outline"
                type="button"
                disabled={busy}
                onClick={() => setReview(null)}
              >
                Cancel
              </Button>
              <Button
                variant="destructive"
                type="button"
                disabled={!area || busy || !!error}
                onClick={() => void confirm()}
              >
                {busy
                  ? "Deallocating…"
                  : area
                    ? "Deallocate " +
                      count +
                      (count === 1 ? " allocation" : " allocations")
                    : "Deallocate"}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
    </>
  );
}
