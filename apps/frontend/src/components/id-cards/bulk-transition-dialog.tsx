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
import type { IdCardBulkTransition, IdCardRead } from "@/lib/api-types";
import { feedback } from "@/lib/feedback";
import { useBulkTransitionIdCards } from "@/lib/id-cards-api";
import { ChoiceGroup } from "./choice-group";
import { ReasonField } from "./reason-field";
import { useDialogSubmit } from "./use-dialog-submit";

export type BulkKind = "ACTIVE" | "REVOKED";
type HandedTo = "SELF" | "OTHER";

const HANDED_TO: ReadonlyArray<{ value: HandedTo; label: string }> = [
  { value: "SELF", label: "The sevadar" },
  { value: "OTHER", label: "Someone else" },
];
const DETAILS_MAX = 255;

const TEXT = {
  ACTIVE: {
    task: "Given to sevadar",
    title: "Mark as given to the sevadar?",
    help: "Use this when the sevadars have collected their cards. Their status changes to Given to sevadar.",
    done: "marked as given to the sevadar",
  },
  REVOKED: {
    task: "Revoke card",
    title: "Revoke the selected cards?",
    help: "A revoked card stops working at check-in. Give the reason.",
    done: "revoked",
  },
} as const;

type Props = {
  kind: BulkKind;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  cards: IdCardRead[];
  onDone: () => void;
};

function cardName(card: IdCardRead): string {
  return [card.sevadar_first_name, card.sevadar_last_name]
    .filter(Boolean)
    .join(" ");
}

export function bulkSuccessText(kind: BulkKind, cards: IdCardRead[]): string {
  const done = TEXT[kind].done;
  if (cards.length === 1) {
    const [only] = cards;
    return `${cardName(only)}'s card (card ${only.card_id}) is ${done}.`;
  }
  return `${cards.length} cards are ${done}.`;
}

type Answers = { reason: string; handedTo: HandedTo; details: string };

function requestFor(
  kind: BulkKind,
  cards: IdCardRead[],
  answers: Answers,
): IdCardBulkTransition | string {
  const task = TEXT[kind].task;
  const reason = answers.reason.trim();
  if (kind === "REVOKED" && !reason) {
    return `${task} cannot be completed because the reason is empty. Type the reason, then try again.`;
  }
  const body: IdCardBulkTransition = {
    card_ids: cards.map((card) => card.id),
    to_status: kind,
  };
  if (kind === "REVOKED") return { ...body, reason };
  const details = answers.details.trim();
  if (answers.handedTo === "OTHER" && !details) {
    return `${task} cannot be completed because who collected the card is empty. Type who collected the card, then try again.`;
  }
  body.handover = {
    handed_to: answers.handedTo,
    handover_details: answers.handedTo === "OTHER" ? details : null,
  };
  return body;
}

export function BulkTransitionDialog(props: Props) {
  const mutation = useBulkTransitionIdCards();
  const busy = mutation.isPending;
  return (
    <Dialog
      open={props.open}
      onOpenChange={(next) => {
        if (!busy) props.onOpenChange(next);
      }}
    >
      <DialogContent showCloseButton={!busy} className="sm:max-w-md">
        <BulkForm
          {...props}
          submit={(body) => mutation.mutateAsync(body)}
          close={() => props.onOpenChange(false)}
        />
      </DialogContent>
    </Dialog>
  );
}

function BulkForm({
  kind,
  cards,
  submit,
  close,
  onDone,
}: Props & {
  submit: (body: IdCardBulkTransition) => Promise<unknown>;
  close: () => void;
}) {
  const baseId = React.useId();
  const text = TEXT[kind];
  const [answers, setAnswers] = React.useState<Answers>({
    reason: "",
    handedTo: "SELF",
    details: "",
  });
  const { message, submitting, run, reject, clearProblem } = useDialogSubmit(
    `${text.task} cannot be completed because the server did not answer. Check the connection, then try again.`,
  );

  function change(next: Partial<Answers>) {
    setAnswers((previous) => ({ ...previous, ...next }));
    clearProblem();
  }

  async function confirm() {
    if (submitting) return;
    const request = requestFor(kind, cards, answers);
    if (typeof request === "string") {
      reject(request);
      return;
    }
    if (!(await run(() => submit(request)))) return;
    feedback.success(bulkSuccessText(kind, cards));
    onDone();
    close();
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{text.title}</DialogTitle>
        <DialogDescription className="text-[var(--ink-soft)]">
          {text.help}
        </DialogDescription>
      </DialogHeader>
      {kind === "ACTIVE" && (
        <ChoiceGroup
          name={`${baseId}-handed`}
          legend="Who collected the cards?"
          options={HANDED_TO}
          value={answers.handedTo}
          onChange={(handedTo) => change({ handedTo })}
          disabled={submitting}
        />
      )}
      {kind === "ACTIVE" && answers.handedTo === "OTHER" && (
        <div className="grid gap-1.5">
          <label htmlFor={`${baseId}-details`} className="text-sm font-medium">
            Who collected the card
          </label>
          <input
            id={`${baseId}-details`}
            value={answers.details}
            maxLength={DETAILS_MAX}
            disabled={submitting}
            onChange={(event) => change({ details: event.target.value })}
            className="h-10 rounded-lg border border-input bg-background px-3 text-base md:text-sm"
          />
        </div>
      )}
      {kind === "REVOKED" && (
        <ReasonField
          id={`${baseId}-reason`}
          value={answers.reason}
          onChange={(reason) => change({ reason })}
          disabled={submitting}
        />
      )}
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
          {submitting ? "Working…" : text.task}
        </Button>
      </DialogFooter>
    </>
  );
}
