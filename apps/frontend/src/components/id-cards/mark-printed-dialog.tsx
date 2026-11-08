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

type Format = NonNullable<IdCardBulkTransition["print_format"]>;
type ReprintCode = NonNullable<IdCardBulkTransition["reprint_reason_code"]>;

const FORMATS: ReadonlyArray<{ value: Format; label: string }> = [
  { value: "PDF", label: "PDF" },
  { value: "BADGY", label: "Badgy" },
  { value: "UNKNOWN", label: "Not known" },
];
const REPRINT_CODES: ReadonlyArray<{ value: ReprintCode; label: string }> = [
  { value: "DAMAGED", label: "Damaged" },
  { value: "OTHER", label: "Other" },
];

type Props = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  cards: IdCardRead[];
  onDone: () => void;
};

type Answers = {
  format: Format | null;
  code: ReprintCode | null;
  text: string;
};

function cardName(card: IdCardRead): string {
  return [card.sevadar_first_name, card.sevadar_last_name]
    .filter(Boolean)
    .join(" ");
}

export function noDownloadPrompt(missing: number, total: number): string {
  if (total === 1) {
    return "The selected card has no recorded download. Choose how it was printed.";
  }
  const who =
    missing === total
      ? `None of the ${total} selected cards has a recorded download.`
      : `${missing} of the ${total} selected cards have no recorded download.`;
  return `${who} Choose how they were printed.`;
}

/** A reprint the operator must explain; SIMS explains the others itself. */
function needsReprintReason(card: IdCardRead): boolean {
  return card.printed_before && !card.auto_reprint_reason;
}

export function autoReasonNote(cards: IdCardRead[]): string | null {
  const automatic = cards.filter(
    (card) => card.printed_before && card.auto_reprint_reason,
  );
  if (automatic.length === 0) return null;
  if (automatic.length === 1) {
    return `1 card was replaced by a QR reset or a new card. SIMS records that reason for it: ${automatic[0].auto_reprint_reason}.`;
  }
  return `${automatic.length} cards were replaced by a QR reset or a new card. SIMS records that reason for them.`;
}

function reprintPrompt(count: number): string {
  return count === 1
    ? "Why is 1 card printed again?"
    : `Why are ${count} cards printed again?`;
}

export function successText(cards: IdCardRead[]): string {
  if (cards.length === 1) {
    const [only] = cards;
    return `${cardName(only)}'s card (card ${only.card_id}) is marked as printed.`;
  }
  return `${cards.length} cards are marked as printed.`;
}

function requestFor(
  cards: IdCardRead[],
  answers: Answers,
): IdCardBulkTransition | string {
  const body: IdCardBulkTransition = {
    card_ids: cards.map((card) => card.id),
    to_status: "PRINTED",
  };
  if (cards.some((card) => !card.download_format)) {
    if (!answers.format) {
      return "Mark printed cannot be completed because the print format is not chosen. Choose PDF, Badgy or Not known, then try again.";
    }
    body.print_format = answers.format;
  }
  if (!cards.some(needsReprintReason)) return body;
  if (!answers.code) {
    return "Mark printed cannot be completed because no reprint reason is chosen. Choose Damaged or Other, then try again.";
  }
  body.reprint_reason_code = answers.code;
  if (answers.code === "OTHER") {
    const reason = answers.text.trim();
    if (!reason) {
      return "Mark printed cannot be completed because the reprint reason is empty. Type the reason, then try again.";
    }
    body.reprint_reason = reason;
  }
  return body;
}

export function MarkPrintedDialog({
  open,
  onOpenChange,
  cards,
  onDone,
}: Props) {
  const mutation = useBulkTransitionIdCards();
  const busy = mutation.isPending;
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!busy) onOpenChange(next);
      }}
    >
      <DialogContent showCloseButton={!busy} className="sm:max-w-md">
        <MarkPrintedForm
          cards={cards}
          submit={(body) => mutation.mutateAsync(body)}
          close={() => onOpenChange(false)}
          onDone={onDone}
        />
      </DialogContent>
    </Dialog>
  );
}

function MarkPrintedForm({
  cards,
  submit,
  close,
  onDone,
}: {
  cards: IdCardRead[];
  submit: (body: IdCardBulkTransition) => Promise<unknown>;
  close: () => void;
  onDone: () => void;
}) {
  const baseId = React.useId();
  const [answers, setAnswers] = React.useState<Answers>({
    format: null,
    code: null,
    text: "",
  });
  const { message, submitting, run, reject, clearProblem } = useDialogSubmit(
    "Mark printed cannot be completed because the server did not answer. Check the connection, then try again.",
  );
  const missing = cards.filter((card) => !card.download_format).length;
  const reprints = cards.filter(needsReprintReason).length;
  const autoNote = autoReasonNote(cards);

  function change(next: Partial<Answers>) {
    setAnswers((previous) => ({ ...previous, ...next }));
    clearProblem();
  }

  async function confirm() {
    if (submitting) return;
    const request = requestFor(cards, answers);
    if (typeof request === "string") {
      reject(request);
      return;
    }
    if (!(await run(() => submit(request)))) return;
    feedback.success(successText(cards));
    onDone();
    close();
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {cards.length === 1
            ? "Mark 1 card as printed?"
            : `Mark ${cards.length} cards as printed?`}
        </DialogTitle>
        <DialogDescription className="text-[var(--ink-soft)]">
          Do this after the cards are printed. Their status changes to Printed.
        </DialogDescription>
      </DialogHeader>
      {missing > 0 && (
        <ChoiceGroup
          name={`${baseId}-format`}
          legend={noDownloadPrompt(missing, cards.length)}
          options={FORMATS}
          value={answers.format}
          onChange={(format) => change({ format })}
          disabled={submitting}
        />
      )}
      {autoNote && (
        <p className="m-0 text-sm text-[var(--ink-soft)]">{autoNote}</p>
      )}
      {reprints > 0 && (
        <>
          <ChoiceGroup
            name={`${baseId}-reprint`}
            legend={reprintPrompt(reprints)}
            note={
              autoNote
                ? "The reason applies to the other reprints only."
                : "The reason applies to the reprints only."
            }
            options={REPRINT_CODES}
            value={answers.code}
            onChange={(code) => change({ code })}
            disabled={submitting}
          />
          {answers.code === "OTHER" && (
            <ReasonField
              id={`${baseId}-text`}
              value={answers.text}
              onChange={(text) => change({ text })}
              disabled={submitting}
            />
          )}
        </>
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
          {submitting ? "Working…" : "Mark printed"}
        </Button>
      </DialogFooter>
    </>
  );
}
