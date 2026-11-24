"use client";

import { TriangleAlertIcon } from "lucide-react";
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
import type { IdCardStatus } from "@/lib/api-types";
import { feedback } from "@/lib/feedback";
import { useUndoQrReset } from "@/lib/people-api";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { useDialogSubmit } from "./use-dialog-submit";

const PRINTED_WARNING =
  "The new card was already printed. If you undo, the new card will stop working at check-in, and the old card will work again.";
const GIVEN_WARNING =
  "The new card was already given to the sevadar. If you undo, the new card will stop working at check-in, and the old card will work again.";

function warningFor(status: IdCardStatus | null): string | null {
  if (status === "PRINTED") return PRINTED_WARNING;
  if (status === "ACTIVE") return GIVEN_WARNING;
  return null;
}

type Props = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  sevadarId: string;
  sevadarName: string;
  /** Status of the card the reset made; a printed card needs a warning. */
  currentStatus: IdCardStatus | null;
};

export function UndoQrResetDialog({
  open,
  onOpenChange,
  sevadarId,
  sevadarName,
  currentStatus,
}: Props) {
  const undo = useUndoQrReset(sevadarId);
  const busy = undo.isPending;
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!busy) onOpenChange(next);
      }}
    >
      <DialogContent showCloseButton={!busy} className="sm:max-w-md">
        <UndoForm
          sevadarName={sevadarName}
          warning={warningFor(currentStatus)}
          submit={(confirmCancelPrinted) =>
            withTotpStepUp(() =>
              undo.mutateAsync({
                confirm_cancel_printed: confirmCancelPrinted,
              }),
            )
          }
          close={() => onOpenChange(false)}
        />
      </DialogContent>
    </Dialog>
  );
}

function UndoForm({
  sevadarName,
  warning,
  submit,
  close,
}: {
  sevadarName: string;
  warning: string | null;
  submit: (confirmCancelPrinted: boolean) => Promise<unknown>;
  close: () => void;
}) {
  const { message, submitting, run } = useDialogSubmit(
    "Undo QR reset cannot be completed because the server did not answer. Check the connection, then try again.",
  );

  async function confirm() {
    if (submitting) return;
    // The warning is the confirmation: true is sent only after it was shown.
    if (await run(() => submit(warning !== null))) {
      feedback.success(
        `The QR reset for ${sevadarName} is undone. The old card works again.`,
      );
      close();
    }
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>Undo the QR reset for {sevadarName}?</DialogTitle>
        {warning ? (
          <DialogDescription className="feedback-inline feedback-inline--warning">
            <TriangleAlertIcon
              className="feedback-inline__icon"
              aria-hidden="true"
            />
            <span className="text-[var(--ink)]">{warning}</span>
          </DialogDescription>
        ) : (
          <DialogDescription className="text-[var(--ink-soft)]">
            The old card will work again at check-in, and the new card will be
            cancelled.
          </DialogDescription>
        )}
      </DialogHeader>
      {message && <InlineFeedback variant="error" description={message} />}
      <DialogFooter>
        <Button
          type="button"
          variant="outline"
          onClick={close}
          disabled={submitting}
        >
          Cancel
        </Button>
        <Button
          type="button"
          variant={warning ? "destructive" : "default"}
          onClick={() => void confirm()}
          disabled={submitting}
        >
          {submitting ? "Working…" : "Undo QR reset"}
        </Button>
      </DialogFooter>
    </>
  );
}
