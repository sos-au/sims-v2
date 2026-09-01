"use client";

import * as React from "react";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import {
  PERSON_DELETION_REASONS,
  useDeletePerson,
  usePersonDeletionPreflight,
  useRetryPersonDeletion,
  type PersonDeletionRequest,
} from "@/lib/person-deletion-api";

type Props = {
  open: boolean;
  type: "SANGAT" | "SEVADAR";
  personId: string;
  onOpenChange: (open: boolean) => void;
  onComplete?: () => void;
};

type DeletionError = { response?: { data?: { detail?: { operation_id?: string } } } };

export function PersonDeleteDialog({ open, type, personId, onOpenChange, onComplete }: Props) {
  const [confirmed, setConfirmed] = React.useState(false);
  const [returned, setReturned] = React.useState<boolean | null>(null);
  const [selected, setSelected] = React.useState<string[]>([]);
  const [reason, setReason] = React.useState("");
  const preflight = usePersonDeletionPreflight(type, personId, open, returned);
  const deletion = useDeletePerson();
  const retry = useRetryPersonDeletion();
  const data = preflight.data;
  const requiresCardReturn = Boolean(data?.required_confirmations.includes("ID_CARDS") || data?.blockers.some((item) => item.code === "RECENT_CARD_ATTENDANCE"));
  const confirmationsComplete = Boolean(data && data.required_confirmations.every((item) => selected.includes(item)));
  const canSubmit = Boolean(data && data.blockers.length === 0 && confirmationsComplete && confirmed && (!requiresCardReturn || returned === true) && !deletion.isPending);

  React.useEffect(() => {
    if (!open) return;
    setConfirmed(false);
    setReturned(null);
    setSelected([]);
    setReason("");
    deletion.reset();
    retry.reset();
  }, [open, type, personId]);


  const submit = () => {
    if (!data || !canSubmit) return;
    const request: PersonDeletionRequest = {
      confirmed,
      confirmations: selected,
      physical_card_returned: requiresCardReturn ? returned : null,
      reason_code: reason ? (reason as PersonDeletionRequest["reason_code"]) : null,
    };
    deletion.mutate({ type, id: personId, request }, { onSuccess: onComplete });
  };

  const operationId = deletion.data?.operation_id || (deletion.error as DeletionError | null)?.response?.data?.detail?.operation_id;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete {type === "SANGAT" ? "Sangat person" : "Sevadar"} permanently</DialogTitle>
          <DialogDescription>This removes the listed profile data. The action cannot be undone.</DialogDescription>
        </DialogHeader>
        {preflight.isPending && <p>Loading deletion preflight...</p>}
        {preflight.isError && <p role="alert">The deletion preflight could not be loaded. Try again.</p>}
        {data && (
          <>
            <div aria-label="Deletion counts">
              {data.groups.map((group) => (
                <details key={group.key}>
                  <summary>{group.key}: {group.count}</summary>
                  {group.details.length > 0 && <ul>{group.details.map((detail, index) => <li key={index}>{Object.values(detail).join(" — ")}</li>)}</ul>}
                </details>
              ))}
            </div>
            {data.blockers.map((blocker) => <p role="alert" key={blocker.code}>{blocker.message}</p>)}
            {data.review_request_id && <p role="status">Duplicate review {data.review_request_id}: {data.review_request_status || "pending"}{data.review_request_action ? ` (${data.review_request_action})` : ""}</p>}
            {data.required_confirmations.map((confirmation) => (
              <label key={confirmation} style={{ display: "block" }}>
                <input type="checkbox" checked={selected.includes(confirmation)} onChange={(event) => setSelected((current) => event.target.checked ? [...current, confirmation] : current.filter((item) => item !== confirmation))} />
                Confirm {confirmation.toLowerCase().replaceAll("_", " ")}
              </label>
            ))}
            {requiresCardReturn && (
              <fieldset>
                <legend>Physical card return</legend>
                <label><input type="radio" name="card-return" checked={returned === true} onChange={() => setReturned(true)} /> Returned</label>
                <label><input type="radio" name="card-return" checked={returned === false} onChange={() => setReturned(false)} /> Not returned</label>
              </fieldset>
            )}
            <label>Reason (optional)
              <select aria-label="Reason" value={reason} onChange={(event) => setReason(event.target.value)}>
                <option value="">No reason provided</option>
                {PERSON_DELETION_REASONS.map((code) => <option key={code} value={code}>{code.replaceAll("_", " ")}</option>)}
              </select>
            </label>
            <label><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> I understand this permanently deletes the record.</label>
          </>
        )}
        <DialogFooter>
          {operationId && <p role="status">Operation {operationId} is pending physical purge.</p>}
          {(deletion.error || retry.error) && <p role="alert">Deletion did not finish. Retry the physical purge if the database commit succeeded.</p>}
          <button type="button" onClick={submit} disabled={!canSubmit}>Delete permanently</button>
          {operationId && <button type="button" onClick={() => retry.mutate(operationId, { onSuccess: onComplete })} disabled={retry.isPending}>Retry purge</button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default PersonDeleteDialog;
