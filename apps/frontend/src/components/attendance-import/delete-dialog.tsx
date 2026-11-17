"use client";

import * as React from "react";
import { TriangleAlert } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { normalizeApiError } from "@/lib/api-error";
import {
  type ActionResult,
  useBulkDelete,
  useDeleteRecords,
} from "@/lib/attendance-intake-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  DELETE_NO_OTHER_TEXT,
  DELETE_NO_REASON,
  DELETE_REASONS,
  type DeleteReasonCode,
  checkInsText,
  deleteButtonText,
  matchedDeleteText,
} from "./import-copy";

type RowRef = { record_id: string; row_version: number };

type Props = {
  centreId: string;
  rows: RowRef[];
  /** The person whose check-ins go; null for a selection in the people table. */
  personName: string | null;
  onDone: (result: ActionResult) => void;
  label?: string;
  initialReason?: DeleteReasonCode;
  /** A selection delete is a bulk action: it also needs the bulk permission. */
  bulk?: boolean;
  /** Matched check-ins in the selection: deleting them also voids their attendance. */
  matched?: number;
};

function DeleteHeader({ rows, personName, matched = 0 }: Props) {
  const title = personName
    ? `Delete ${personName}'s check-ins?`
    : "Delete the selected check-ins?";
  return (
    <DialogHeader>
      <DialogTitle>{title}</DialogTitle>
      <DialogDescription>
        {checkInsText(rows.length)} will be taken out of the queue and never
        count as attendance. You can undo this afterwards.
      </DialogDescription>
      {matched > 0 && (
        <p className="import-person__notice">
          <TriangleAlert aria-hidden="true" />
          {matchedDeleteText(matched)}
        </p>
      )}
    </DialogHeader>
  );
}

export function DeleteDialog(props: Props) {
  const { centreId, bulk = false, label = "Not a sevadar: delete" } = props;
  const { canInCentre } = useCurrentUser();
  const [open, setOpen] = React.useState(false);
  const allowed =
    canInCentre("attendance_import.delete", centreId) &&
    (!bulk || canInCentre("attendance_import.bulk", centreId));
  if (!allowed) return null;
  return (
    <>
      <button
        type="button"
        className="btn btn-ghost"
        onClick={() => setOpen(true)}
      >
        {label}
      </button>
      <Dialog open={open} onOpenChange={setOpen}>
        {open && <DeleteForm {...props} close={() => setOpen(false)} />}
      </Dialog>
    </>
  );
}

function ReasonChoices({
  reason,
  other,
  busy,
  onReason,
  onOther,
}: {
  reason: DeleteReasonCode | null;
  other: string;
  busy: boolean;
  onReason: (reason: DeleteReasonCode) => void;
  onOther: (text: string) => void;
}) {
  const otherId = React.useId();
  return (
    <>
      <fieldset className="task8-fieldset" disabled={busy}>
        <legend>Why is this not a sevadar?</legend>
        {DELETE_REASONS.map((item) => (
          <label className="task8-check-row" key={item.value}>
            <input
              type="radio"
              name="import-delete-reason"
              value={item.value}
              checked={reason === item.value}
              onChange={() => onReason(item.value)}
            />
            {item.label}
          </label>
        ))}
      </fieldset>
      {reason === "OTHER" && (
        <label className="task8-field" htmlFor={otherId}>
          <span>Type the reason</span>
          <textarea
            id={otherId}
            rows={2}
            maxLength={500}
            value={other}
            disabled={busy}
            onChange={(event) => onOther(event.target.value)}
          />
        </label>
      )}
    </>
  );
}

function useDeleteSubmit(
  {
    centreId,
    rows,
    onDone,
    bulk,
  }: Pick<Props, "centreId" | "rows" | "onDone" | "bulk">,
  close: () => void,
) {
  const single = useDeleteRecords();
  const many = useBulkDelete();
  const remove = bulk ? many : single;
  const [problem, setProblem] = React.useState<string | null>(null);

  function confirm(reason: DeleteReasonCode | null, other: string) {
    const text = other.trim();
    if (!reason || (reason === "OTHER" && !text)) {
      setProblem(reason ? DELETE_NO_OTHER_TEXT : DELETE_NO_REASON);
      return;
    }
    setProblem(null);
    remove.mutate(
      {
        centre_id: centreId,
        rows,
        reason_code: reason,
        reason_text: reason === "OTHER" ? text : null,
      },
      {
        onSuccess: (result) => {
          close();
          onDone(result);
        },
        onError: (caught) =>
          setProblem(
            normalizeApiError(caught, {
              title: "The check-ins were not deleted",
              description:
                "The server did not answer. Check the connection, then try again.",
            }).description,
          ),
      },
    );
  }

  return { confirm, problem, setProblem, busy: remove.isPending };
}

function DeleteForm(props: Props & { close: () => void }) {
  const { rows, close } = props;
  const [reason, setReason] = React.useState<DeleteReasonCode | null>(
    props.initialReason ?? null,
  );
  const [other, setOther] = React.useState("");
  const { confirm, problem, setProblem, busy } = useDeleteSubmit(props, close);
  return (
    <DialogContent
      className="task8-dialog import-dialog"
      showCloseButton={!busy}
    >
      <DeleteHeader {...props} />
      <div className="task8-dialog-body">
        <ReasonChoices
          reason={reason}
          other={other}
          busy={busy}
          onReason={(next) => {
            setReason(next);
            setProblem(null);
          }}
          onOther={(text) => {
            setOther(text);
            setProblem(null);
          }}
        />
        {problem && <InlineFeedback variant="error" description={problem} />}
      </div>
      <DialogFooter className="task8-dialog-footer">
        <button
          type="button"
          className="btn btn-ghost"
          disabled={busy}
          onClick={close}
        >
          Cancel
        </button>
        <button
          type="button"
          className="btn btn-danger"
          disabled={busy}
          onClick={() => confirm(reason, other)}
        >
          {busy ? "Deleting…" : deleteButtonText(rows.length)}
        </button>
      </DialogFooter>
    </DialogContent>
  );
}
