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
import type { CardBulkCommentRequest, IdCardRead } from "@/lib/api-types";
import { feedback } from "@/lib/feedback";
import { useAddCardComments } from "@/lib/id-cards-api";
import { useDialogSubmit } from "./use-dialog-submit";

export const COMMENT_MAX_LENGTH = 2000;
const TASK = "Add comment";

type Props = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  cards: IdCardRead[];
  onDone: () => void;
};

export function commentSuccessText(cards: IdCardRead[]): string {
  if (cards.length === 1) {
    const [only] = cards;
    const name = [only.sevadar_first_name, only.sevadar_last_name]
      .filter(Boolean)
      .join(" ");
    if (!name) return "A comment was added to this card.";
    return `A comment was added to ${name}'s card (card ${only.card_id}).`;
  }
  return `A comment was added to ${cards.length} cards.`;
}

export function CommentDialog(props: Props) {
  const mutation = useAddCardComments();
  const busy = mutation.isPending;
  return (
    <Dialog
      open={props.open}
      onOpenChange={(next) => {
        if (!busy) props.onOpenChange(next);
      }}
    >
      <DialogContent showCloseButton={!busy} className="sm:max-w-md">
        <CommentForm
          {...props}
          submit={(body) => mutation.mutateAsync(body)}
          close={() => props.onOpenChange(false)}
        />
      </DialogContent>
    </Dialog>
  );
}

function CommentForm({
  cards,
  submit,
  close,
  onDone,
}: Props & {
  submit: (body: CardBulkCommentRequest) => Promise<unknown>;
  close: () => void;
}) {
  const fieldId = React.useId();
  const [comment, setComment] = React.useState("");
  const { message, submitting, run, reject, clearProblem } = useDialogSubmit(
    `${TASK} cannot be completed because the server did not answer. Check the connection, then try again.`,
  );

  async function confirm() {
    if (submitting) return;
    const text = comment.trim();
    if (!text) {
      reject(
        `${TASK} cannot be completed because the comment is empty. Type the comment, then try again.`,
      );
      return;
    }
    const body = { card_ids: cards.map((card) => card.id), comment: text };
    if (!(await run(() => submit(body)))) return;
    feedback.success(commentSuccessText(cards));
    onDone();
    close();
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {cards.length === 1 ? "Add a comment to this card" : "Add a comment"}
        </DialogTitle>
        <DialogDescription className="text-[var(--ink-soft)]">
          {cards.length === 1
            ? "This becomes the card's latest comment. The card history keeps the earlier ones."
            : `This comment is added to ${cards.length} cards and becomes each card's latest comment. The card history keeps the earlier ones.`}
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-1.5">
        <label htmlFor={fieldId} className="text-sm font-medium">
          Comment
        </label>
        <textarea
          id={fieldId}
          value={comment}
          onChange={(event) => {
            setComment(event.target.value);
            clearProblem();
          }}
          disabled={submitting}
          maxLength={COMMENT_MAX_LENGTH}
          rows={4}
          aria-describedby={`${fieldId}-count`}
          className="min-h-24 rounded-lg border border-input bg-background px-3 py-2 text-base font-normal outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 md:text-sm"
        />
        <p
          id={`${fieldId}-count`}
          className="m-0 text-xs text-[var(--ink-soft)]"
        >
          {comment.length} of {COMMENT_MAX_LENGTH} characters
        </p>
      </div>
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
          {submitting ? "Working…" : TASK}
        </Button>
      </DialogFooter>
    </>
  );
}
