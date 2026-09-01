"use client";

import * as React from "react";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useDeletePerson, usePersonDeletionPreflight, useRetryPersonDeletion, type PersonDeletionRequest } from "@/lib/person-deletion-api";

type Props = {
  open: boolean;
  type: "SANGAT" | "SEVADAR";
  personId: string;
  onOpenChange: (open: boolean) => void;
  onComplete?: () => void;
};

export function PersonDeleteDialog({ open, type, personId, onOpenChange, onComplete }: Props) {
  const preflight = usePersonDeletionPreflight(type, personId, open);
  const deletion = useDeletePerson();
  const retry = useRetryPersonDeletion();
  const [confirmed, setConfirmed] = React.useState(false);
  const [returned, setReturned] = React.useState<boolean | null>(null);
  const [selected, setSelected] = React.useState<string[]>([]);
  const [reason, setReason] = React.useState("");
  const data = preflight.data;
  React.useEffect(() => {
    if (data) setSelected(data.required_confirmations);
  }, [data]);
  const submit = () => {
    if (!data) return;
    const request: PersonDeletionRequest = {
      confirmed,
      confirmations: selected,
      physical_card_returned: returned,
      reason_code: reason || null,
    };
    deletion.mutate({ type, id: personId, request }, {
      onSuccess: onComplete,
    });
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete {type === "SANGAT" ? "Sangat person" : "Sevadar"} permanently</DialogTitle>
          <DialogDescription>This removes selected profile data. The action cannot be undone.</DialogDescription>
        </DialogHeader>
        {preflight.isPending && <p>Loading deletion preflight...</p>}
        {preflight.isError && <p role="alert">The deletion preflight could not be loaded.</p>}
        {data && <>
          <div aria-label="Deletion counts">
            {data.groups.map((group) => <details key={group.key}><summary>{group.key}: {group.count}</summary>{group.details.length > 0 && <ul>{group.details.map((detail, index) => <li key={index}>{Object.values(detail).join(" — ")}</li>)}</ul>}</details>)}
          </div>
          {data.blockers.map((blocker) => <p role="alert" key={blocker.code}>{blocker.message}</p>)}
          {data.required_confirmations.map((confirmation) => <label key={confirmation} style={{ display: "block" }}><input type="checkbox" checked={selected.includes(confirmation)} onChange={(event) => setSelected((current) => event.target.checked ? [...current, confirmation] : current.filter((item) => item !== confirmation))} /> Confirm {confirmation.toLowerCase().replaceAll("_", " ")}</label>)}
          {data.required_confirmations.includes("ID_CARDS") && <fieldset><legend>Physical card return</legend><label><input type="radio" name="card-return" checked={returned === true} onChange={() => setReturned(true)} /> Returned</label><label><input type="radio" name="card-return" checked={returned === false} onChange={() => setReturned(false)} /> Not returned</label></fieldset>}
          <label>Reason (optional controlled code)<input value={reason} maxLength={64} onChange={(event) => setReason(event.target.value)} /></label>
          <label><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> I understand this permanently deletes the record.</label>
        </>}
        <DialogFooter>
          {deletion.error && <p role="alert">Deletion did not finish. If the database commit succeeded, retry the physical purge.</p>}
          <button type="button" onClick={submit} disabled={!data || data.blockers.length > 0 || !confirmed || deletion.isPending}>Delete permanently</button>
          {deletion.error && <button type="button" onClick={() => { const error = deletion.error as { response?: { data?: { detail?: { operation_id?: string } } } }; const operationId = error.response?.data?.detail?.operation_id; if (operationId) retry.mutate(operationId); }}>Retry purge</button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default PersonDeleteDialog;
