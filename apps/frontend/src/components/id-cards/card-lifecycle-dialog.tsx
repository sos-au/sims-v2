"use client";

import * as React from "react";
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
import { feedback } from "@/lib/feedback";
import { useIssueNewCard, useReinstateCard } from "@/lib/id-cards-api";
import { ReasonField } from "./reason-field";
import { useDialogSubmit } from "./use-dialog-submit";

export type CardLifecycleAction = "reinstate" | "issue-new";

type Copy = {
  button: string;
  title: (name: string) => string;
  description: string;
  missingReason: string;
  success: (name: string, cardId: string | null) => string;
};

const COPY: Record<CardLifecycleAction, Copy> = {
  reinstate: {
    button: "Reinstate card",
    title: (name) => `Reinstate ${name}'s card?`,
    description: "The card will work again at check-in, with the same QR code.",
    missingReason: "Type why you are reinstating this card.",
    success: (name, cardId) =>
      cardId
        ? `${name}'s card (card ${cardId}) is reinstated.`
        : `${name}'s card is reinstated.`,
  },
  "issue-new": {
    button: "Issue new card",
    title: (name) => `Issue a new card for ${name}?`,
    description:
      "A new card with the same card ID and a new QR code will be ready to print. The old card stays turned off.",
    missingReason: "Type why you are issuing a new card.",
    success: (name, cardId) =>
      cardId
        ? `A new card is ready to print for ${name} (card ${cardId}).`
        : `A new card is ready to print for ${name}.`,
  },
};

type Props = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  action: CardLifecycleAction;
  /** The card row's id, used in the request path. */
  cardRowId: string;
  /** The printed card ID, used in the copy. */
  cardId: string | null;
  sevadarName: string;
};

export function CardLifecycleDialog({
  open,
  onOpenChange,
  action,
  cardRowId,
  cardId,
  sevadarName,
}: Props) {
  const reinstate = useReinstateCard(cardRowId);
  const issueNew = useIssueNewCard(cardRowId);
  const mutation = action === "reinstate" ? reinstate : issueNew;
  const busy = mutation.isPending;
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!busy) onOpenChange(next);
      }}
    >
      <DialogContent showCloseButton={!busy} className="sm:max-w-md">
        <LifecycleForm
          copy={COPY[action]}
          sevadarName={sevadarName}
          cardId={cardId}
          submit={(reason) => mutation.mutateAsync({ reason })}
          close={() => onOpenChange(false)}
        />
      </DialogContent>
    </Dialog>
  );
}

function LifecycleForm({
  copy,
  sevadarName,
  cardId,
  submit,
  close,
}: {
  copy: Copy;
  sevadarName: string;
  cardId: string | null;
  submit: (reason: string) => Promise<unknown>;
  close: () => void;
}) {
  const reasonId = React.useId();
  const [reason, setReason] = React.useState("");
  const { message, submitting, run, reject, clearProblem } = useDialogSubmit(
    `${copy.button} cannot be completed because the server did not answer. Check the connection, then try again.`,
  );

  async function confirm() {
    if (submitting) return;
    const trimmed = reason.trim();
    if (!trimmed) {
      reject(copy.missingReason);
      return;
    }
    if (await run(() => submit(trimmed))) {
      feedback.success(copy.success(sevadarName, cardId));
      close();
    }
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{copy.title(sevadarName)}</DialogTitle>
        <DialogDescription className="text-[var(--ink-soft)]">
          {copy.description}
        </DialogDescription>
      </DialogHeader>
      <ReasonField
        id={reasonId}
        value={reason}
        onChange={(value) => {
          setReason(value);
          clearProblem();
        }}
        disabled={submitting}
      />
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
          onClick={() => void confirm()}
          disabled={submitting}
        >
          {submitting ? "Working…" : copy.button}
        </Button>
      </DialogFooter>
    </>
  );
}
