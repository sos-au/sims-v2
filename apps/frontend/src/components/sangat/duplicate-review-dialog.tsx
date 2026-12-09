"use client";

import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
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
  DuplicateEmergencyContactDecision,
  DuplicateReviewInput,
} from "@/lib/duplicate-matching-api";
import { InlineFeedback } from "@/components/feedback/inline-feedback";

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
  candidates?: DuplicateCandidate[];
  submitted: DuplicateSubmitted;
  centreId: string;
  onOpenChange: (open: boolean) => void;
  onUseExisting?: (candidate: DuplicateCandidate) => void;
  onConfirm: (review: DuplicateReviewInput) => void;
  submitting?: boolean;
  conflictMessage?: string | null;
  showEmail?: boolean;
};

const FIELDS = [
  ["name", "Name"],
  ["mobile", "Mobile"],
  ["email", "Email"],
  ["suburb", "Suburb"],
] as const;

function displayName(value: {
  first_name?: string | null;
  last_name?: string | null;
}) {
  return (
    [value.first_name, value.last_name].filter(Boolean).join(" ") ||
    "Not recorded"
  );
}

function valueFor(
  field: string,
  value: DuplicateSubmitted | DuplicateCandidate,
): string {
  if (field === "name") return displayName(value);
  const key = field as "mobile" | "email" | "suburb";
  return value[key] || "Not recorded";
}
function contactIdentity(contact: DuplicateEmergencyContact) {
  return [
    contact.name,
    contact.phone || "",
    contact.relationship || "",
    contact.is_primary ? "true" : "false",
  ].join("\u0000");
}

function contactKey(contact: DuplicateEmergencyContact, index: number) {
  return `${index}:${contact.name}:${contact.phone || ""}`;
}

export function DuplicateReviewDialog(props: Props) {
  const candidateKey =
    props.candidates?.map((item) => item.candidate_id).join(",") || "";
  const resetKey = `${props.open ? "open" : "closed"}:${props.candidate?.candidate_id || ""}:${candidateKey}`;
  return <DuplicateReviewDialogContent key={resetKey} {...props} />;
}

function DuplicateReviewDialogContent({
  open,
  candidate: initialCandidate,
  candidates = [],
  submitted,
  centreId,
  onOpenChange,
  onUseExisting,
  onConfirm,
  submitting = false,
  conflictMessage = null,
  showEmail = true,
}: Props) {
  const candidateList = candidates.length
    ? candidates
    : initialCandidate
      ? [initialCandidate]
      : [];
  const firstCandidateId =
    initialCandidate?.candidate_id || candidateList[0]?.candidate_id || "";
  const [selectedId, setSelectedId] = React.useState(firstCandidateId);
  const [reviewMode, setReviewMode] = React.useState(false);
  const [decisions, setDecisions] = React.useState<Record<string, string>>({});
  const [emergencyDecisions, setEmergencyDecisions] = React.useState<
    Record<string, string>
  >({});
  const candidate =
    candidateList.find((item) => item.candidate_id === selectedId) ||
    candidateList[0];
  const fields = showEmail
    ? FIELDS
    : FIELDS.filter(([field]) => field !== "email");

  if (!candidate) return null;

  const contacts = Array.from(
    new Map(
      [
        ...(candidate.emergency_contacts || []),
        ...(submitted.emergency_contacts || []),
      ].map((item) => [contactIdentity(item), item]),
    ).values(),
  );
  const candidateScores = Object.fromEntries(
    candidateList.map((item) => [item.candidate_id, item.score]),
  );
  const confirm = () => {
    const emergencyContactDecisions: DuplicateEmergencyContactDecision[] =
      contacts.map((contact, index) => ({
        contact,
        decision: (emergencyDecisions[contactKey(contact, index)] ||
          "LEAVE_UNCHANGED") as DuplicateEmergencyContactDecision["decision"],
      }));
    onConfirm({
      centre_id: centreId,
      candidate_ids: candidateList.map((item) => item.candidate_id),
      candidate_scores: candidateScores,
      score: candidate.score,
      action: reviewMode ? "USE_EXISTING" : "CREATE_SEPARATE",
      field_decisions: {
        ...decisions,
        emergency_contacts: emergencyContactDecisions,
      },
      result_sangat_id: reviewMode ? candidate.candidate_id : null,
      linked_sangat_id: reviewMode ? candidate.candidate_id : null,
    });
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="task8-dialog task8-duplicate-dialog">
        <DialogHeader>
          <DialogTitle>Possible duplicate person</DialogTitle>
          <DialogDescription>
            Compare the submitted details with the existing record before
            saving.
          </DialogDescription>
        </DialogHeader>
        <div className="task8-dialog-body">
          {conflictMessage && (
            <InlineFeedback
              variant="warning"
              title="Duplicate review conflict"
              description={conflictMessage}
              action={{
                label: "Review comparison",
                onClick: () => {
                  setReviewMode(false);
                  setDecisions({});
                  setEmergencyDecisions({});
                },
              }}
            />
          )}
          {candidateList.length > 1 && (
            <label className="task8-field">
              <span>Candidate</span>
              <select
                aria-label="Duplicate candidate"
                value={candidate.candidate_id}
                onChange={(event) => {
                  setSelectedId(event.target.value);
                  setDecisions({});
                  setEmergencyDecisions({});
                  const next = candidateList.find(
                    (item) => item.candidate_id === event.target.value,
                  );
                  if (next) onUseExisting?.(next);
                }}
              >
                {candidateList.map((item) => (
                  <option key={item.candidate_id} value={item.candidate_id}>
                    {displayName(item)} ({item.score}/100)
                  </option>
                ))}
              </select>
            </label>
          )}
          <div className="task8-duplicate-summary">
            <div>
              <strong>Centre</strong>
              <span>
                {candidate.centre_name || candidate.centre_id || "Not recorded"}
              </span>
            </div>
            <div>
              <strong>Match score</strong>
              <span>{candidate.score}/100</span>
            </div>
          </div>
          <div
            className="task8-duplicate-table"
            role="table"
            aria-label="Duplicate details comparison"
          >
            <div
              className="task8-duplicate-row task8-duplicate-heading"
              role="row"
            >
              <strong role="columnheader">Field</strong>
              <strong role="columnheader">Existing / submitted</strong>
              {reviewMode && <strong>Decision</strong>}
            </div>
            {fields.map(([field, label]) => (
              <div className="task8-duplicate-row" role="row" key={field}>
                <strong role="rowheader">{label}</strong>
                <span role="cell" className="task8-duplicate-value-pair">
                  <span>
                    <strong className="task8-duplicate-mobile-label">
                      Existing
                    </strong>
                    {valueFor(field, candidate)}
                  </span>
                  <span aria-hidden="true"> / </span>
                  <span>
                    <strong className="task8-duplicate-mobile-label">
                      Submitted
                    </strong>
                    {valueFor(field, submitted)}
                  </span>
                </span>
                {reviewMode && (
                  <select
                    aria-label={`${label} decision`}
                    value={decisions[field] || "LEAVE_UNCHANGED"}
                    onChange={(event) =>
                      setDecisions((current) => ({
                        ...current,
                        [field]: event.target.value,
                      }))
                    }
                  >
                    <option value="KEEP_EXISTING">Keep existing</option>
                    <option value="USE_SUBMITTED">Use submitted</option>
                    <option value="LEAVE_UNCHANGED">Leave unchanged</option>
                  </select>
                )}
              </div>
            ))}
          </div>
          <div className="task8-duplicate-contacts">
            <strong>Emergency contacts</strong>
            {contacts.length === 0 && (
              <span className="task8-dialog-status">None recorded</span>
            )}
            {contacts.map((contact, index) => {
              const key = contactKey(contact, index);
              return (
                <div className="task8-duplicate-contact" key={key}>
                  <span>
                    {contact.name} {contact.phone || ""}
                  </span>
                  {reviewMode && (
                    <select
                      aria-label={`Emergency contact ${contact.name} decision`}
                      value={emergencyDecisions[key] || "LEAVE_UNCHANGED"}
                      onChange={(event) =>
                        setEmergencyDecisions((current) => ({
                          ...current,
                          [key]: event.target.value,
                        }))
                      }
                    >
                      <option value="KEEP_EXISTING">Keep existing</option>
                      <option value="USE_SUBMITTED">Use submitted</option>
                      <option value="LEAVE_UNCHANGED">Leave unchanged</option>
                    </select>
                  )}
                </div>
              );
            })}
          </div>
        </div>
        <DialogFooter className="task8-dialog-footer">
          {!reviewMode ? (
            <>
              <SimsActionButton
                type="button"
                className="btn btn-ghost"
                onClick={() => {
                  setReviewMode(true);
                  onUseExisting?.(candidate);
                }}
              >
                Use existing
              </SimsActionButton>
              <SimsActionButton
                type="button"
                className="btn btn-primary"
                onClick={confirm}
                disabled={submitting}
              >
                {submitting ? "Saving…" : "Confirm separate"}
              </SimsActionButton>
            </>
          ) : (
            <SimsActionButton
              type="button"
              className="btn btn-primary"
              onClick={confirm}
              disabled={submitting}
            >
              {submitting ? "Saving…" : "Confirm use existing"}
            </SimsActionButton>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default DuplicateReviewDialog;
