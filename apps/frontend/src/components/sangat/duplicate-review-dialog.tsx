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
  candidates?: DuplicateCandidate[];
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

function normaliseContactPart(value: string | null | undefined, kind: "name" | "mobile") {
  const raw = (value || "").normalize("NFKD").replace(/\p{M}/gu, "");
  if (kind === "mobile") {
    const digits = raw.replace(/\D/gu, "");
    return digits.startsWith("61") && digits.length === 11 ? `0${digits.slice(2)}` : digits;
  }
  const tokens = raw.replace(/[^\p{L}\p{N}]+/gu, " ").toLowerCase().trim().split(/\s+/).filter(Boolean);
  return kind === "name" ? tokens.sort().join(" ") : tokens.join(" ");
}

function contactKey(contact: DuplicateEmergencyContact) {
  return `${normaliseContactPart(contact.name, "name")}|${normaliseContactPart(contact.phone, "mobile")}`;
}

export function DuplicateReviewDialog({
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
}: Props) {
  const candidateList = candidates.length ? candidates : initialCandidate ? [initialCandidate] : [];
  const firstCandidateId = initialCandidate?.candidate_id || candidateList[0]?.candidate_id || "";
  const [selectedId, setSelectedId] = React.useState(firstCandidateId);
  const [reviewMode, setReviewMode] = React.useState(false);
  const [decisions, setDecisions] = React.useState<Record<string, string>>({});
  const [emergencyDecisions, setEmergencyDecisions] = React.useState<Record<string, string>>({});
  const candidate = candidateList.find((item) => item.candidate_id === selectedId) || candidateList[0];

  React.useEffect(() => {
    setSelectedId(firstCandidateId);
  }, [firstCandidateId]);

  React.useEffect(() => {
    setDecisions({});
    setEmergencyDecisions({});
  }, [selectedId]);

  React.useEffect(() => {
    if (!open) {
      setReviewMode(false);
      setDecisions({});
      setEmergencyDecisions({});
    }
  }, [open]);

  if (!candidate) return null;

  const contacts = Array.from(
    new Map(
      [...(candidate.emergency_contacts || []), ...(submitted.emergency_contacts || [])].map((item) => [
        contactKey(item), item,
      ]),
    ).values(),
  );
  const candidateScores = Object.fromEntries(candidateList.map((item) => [item.candidate_id, item.score]));
  const confirm = () => {
    onConfirm({
      centre_id: centreId,
      candidate_ids: candidateList.map((item) => item.candidate_id),
      candidate_scores: candidateScores,
      score: candidate.score,
      action: reviewMode ? "USE_EXISTING" : "CREATE_SEPARATE",
      field_decisions: { ...decisions, emergency_contacts: emergencyDecisions },
      result_sangat_id: reviewMode ? candidate.candidate_id : null,
      linked_sangat_id: reviewMode ? candidate.candidate_id : null,
    });
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Possible duplicate person</DialogTitle>
          <DialogDescription>Compare the submitted details with the existing record before saving.</DialogDescription>
        </DialogHeader>
        {conflictMessage && <p role="alert" style={{ color: "var(--danger, #b42318)" }}>{conflictMessage}</p>}
        {candidateList.length > 1 && (
          <label>
            Candidate
            <select aria-label="Duplicate candidate" value={candidate.candidate_id} onChange={(event) => {
              setSelectedId(event.target.value);
              const next = candidateList.find((item) => item.candidate_id === event.target.value);
              if (next) onUseExisting?.(next);
            }}>
              {candidateList.map((item) => <option key={item.candidate_id} value={item.candidate_id}>{displayName(item)} ({item.score}/100)</option>)}
            </select>
          </label>
        )}
        <div style={{ display: "grid", gap: 8 }}>
          <div><strong>Centre:</strong> {candidate.centre_name || candidate.centre_id || "Not recorded"}</div>
          <div><strong>Score:</strong> {candidate.score}/100</div>
          {FIELDS.map(([field, label]) => (
            <div key={field} style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
              <strong>{label}</strong><span>{valueFor(field, candidate)} / {valueFor(field, submitted)}</span>
              {reviewMode && <select aria-label={`${label} decision`} value={decisions[field] || "LEAVE_UNCHANGED"} onChange={(event) => setDecisions((current) => ({ ...current, [field]: event.target.value }))}>
                <option value="KEEP_EXISTING">Keep existing</option><option value="USE_SUBMITTED">Use submitted</option><option value="LEAVE_UNCHANGED">Leave unchanged</option>
              </select>}
            </div>
          ))}
          <div><strong>Emergency contacts:</strong></div>
          {contacts.map((contact, index) => {
            const key = String(index);
            return <div key={contactKey(contact)}>{contact.name} {contact.phone || ""}{reviewMode && <select aria-label={`Emergency contact ${contact.name} decision`} value={emergencyDecisions[key] || "LEAVE_UNCHANGED"} onChange={(event) => setEmergencyDecisions((current) => ({ ...current, [key]: event.target.value }))}>
              <option value="KEEP_EXISTING">Keep existing</option><option value="USE_SUBMITTED">Use submitted</option><option value="LEAVE_UNCHANGED">Leave unchanged</option>
            </select>}</div>;
          })}
        </div>
        <DialogFooter>
          {!reviewMode ? <><button type="button" onClick={() => { setReviewMode(true); onUseExisting?.(candidate); }}>Use existing</button><button type="button" onClick={confirm} disabled={submitting}>Confirm separate</button></> : <button type="button" onClick={confirm} disabled={submitting}>Confirm use existing</button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default DuplicateReviewDialog;
