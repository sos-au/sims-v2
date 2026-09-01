"use client";

import * as React from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import type {
  DuplicateCandidate,
  DuplicateEmergencyContact,
  DuplicateReviewInput,
} from "@/lib/duplicate-matching-api";

export type DuplicateSubmitted = {
  first_name?: string | null;
  last_name?: string | null;
  mobile?: string | null;
  email?: string | null;
  suburb?: string | null;
  emergency_contacts?: DuplicateEmergencyContact[];
};

type Props = {
  open: boolean;
  candidate: DuplicateCandidate | null;
  submitted: DuplicateSubmitted;
  centreId: string;
  onOpenChange: (open: boolean) => void;
  onUseExisting?: (candidate: DuplicateCandidate) => void;
  onConfirm: (review: DuplicateReviewInput) => void;
  submitting?: boolean;
  conflictMessage?: string | null;
};

const FIELDS = [
  ["name", "Name"],
  ["mobile", "Mobile"],
  ["email", "Email"],
  ["suburb", "Suburb"],
] as const;

function displayName(value: { first_name?: string | null; last_name?: string | null }) {
  return [value.first_name, value.last_name].filter(Boolean).join(" ") || "Not recorded";
}

function valueFor(field: string, value: DuplicateSubmitted | DuplicateCandidate): string {
  if (field === "name") return displayName(value);
  const key = field as "mobile" | "email" | "suburb";
  return value[key] || "Not recorded";
}

export function DuplicateReviewDialog({
  open,
  candidate,
  submitted,
  centreId,
  onOpenChange,
  onUseExisting,
  onConfirm,
  submitting = false,
  conflictMessage = null,
}: Props) {
  const [reviewMode, setReviewMode] = React.useState(false);
  const [decisions, setDecisions] = React.useState<Record<string, string>>({});

  React.useEffect(() => {
    if (!open) {
      setReviewMode(false);
      setDecisions({});
    }
  }, [open]);

  if (!candidate) return null;

  const setDecision = (field: string, decision: string) => {
    setDecisions((current) => ({ ...current, [field]: decision }));
  };

  const confirm = () => {
    onConfirm({
      centre_id: centreId,
      candidate_ids: [candidate.candidate_id],
      score: candidate.score,
      action: reviewMode ? "USE_EXISTING" : "CREATE_SEPARATE",
      field_decisions: decisions,
      result_sangat_id: reviewMode ? candidate.candidate_id : null,
      linked_sangat_id: reviewMode ? candidate.candidate_id : null,
    });
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Possible duplicate person</DialogTitle>
          <DialogDescription>
            Compare the submitted details with the existing record before saving.
          </DialogDescription>
        </DialogHeader>
        {conflictMessage && (
          <p role="alert" style={{ color: "var(--danger, #b42318)" }}>
            {conflictMessage}
          </p>
        )}
        <div style={{ display: "grid", gap: 8 }}>
          <div><strong>Centre:</strong> {candidate.centre_name || candidate.centre_id || "Not recorded"}</div>
          <div><strong>Score:</strong> {candidate.score}/100</div>
          {FIELDS.map(([field, label]) => (
            <div key={field} style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
              <strong>{label}</strong>
              <span>{valueFor(field, candidate)} / {valueFor(field, submitted)}</span>
              {reviewMode && (
                <select
                  aria-label={`${label} decision`}
                  value={decisions[field] || "LEAVE_UNCHANGED"}
                  onChange={(event) => setDecision(field, event.target.value)}
                >
                  <option value="KEEP_EXISTING">Keep existing</option>
                  <option value="USE_SUBMITTED">Use submitted</option>
                  <option value="LEAVE_UNCHANGED">Leave unchanged</option>
                </select>
              )}
            </div>
          ))}
          <div><strong>Emergency contacts:</strong></div>
          {(candidate.emergency_contacts || []).map((contact) => (
            <div key={`${contact.name}-${contact.phone || ""}`}>
              {contact.name} {contact.phone || ""}
              {reviewMode && (
                <select
                  aria-label={`Emergency contact ${contact.name} decision`}
                  value={decisions[`emergency:${contact.name}`] || "LEAVE_UNCHANGED"}
                  onChange={(event) => setDecision(`emergency:${contact.name}`, event.target.value)}
                >
                  <option value="KEEP_EXISTING">Keep existing</option>
                  <option value="USE_SUBMITTED">Use submitted</option>
                  <option value="LEAVE_UNCHANGED">Leave unchanged</option>
                </select>
              )}
            </div>
          ))}
        </div>
        <DialogFooter>
          {!reviewMode ? (
            <>
              <button type="button" onClick={() => { setReviewMode(true); onUseExisting?.(candidate); }}>
                Use existing
              </button>
              <button type="button" onClick={confirm} disabled={submitting}>
                Confirm separate
              </button>
            </>
          ) : (
            <button type="button" onClick={confirm} disabled={submitting}>
              Confirm use existing
            </button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default DuplicateReviewDialog;
