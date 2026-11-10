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
import type { QrResetRequest } from "@/lib/api-types";
import { feedback } from "@/lib/feedback";
import { QR_RESET_REASON_LABEL } from "@/lib/id-card-labels";
import { useResetQrCode } from "@/lib/people-api";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { ReasonField } from "./reason-field";
import { useDialogSubmit } from "./use-dialog-submit";

type ReasonCode = QrResetRequest["reason_code"];

const REASON_CODES: readonly ReasonCode[] = [
  "CARD_DAMAGED_RETURNED",
  "CARD_LOST",
  "OTHER",
];

type Props = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  sevadarId: string;
  sevadarName: string;
};

export function QrResetDialog({
  open,
  onOpenChange,
  sevadarId,
  sevadarName,
}: Props) {
  const reset = useResetQrCode(sevadarId);
  const busy = reset.isPending;
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!busy) onOpenChange(next);
      }}
    >
      <DialogContent showCloseButton={!busy} className="sm:max-w-md">
        <QrResetForm
          sevadarName={sevadarName}
          submit={(body) => withTotpStepUp(() => reset.mutateAsync(body))}
          close={() => onOpenChange(false)}
        />
      </DialogContent>
    </Dialog>
  );
}

function requestFor(
  code: ReasonCode | null,
  text: string,
): QrResetRequest | string {
  if (!code) return "Choose why you are resetting the QR code.";
  if (code !== "OTHER") return { reason_code: code };
  const reason = text.trim();
  return reason
    ? { reason_code: code, reason }
    : "Type the reason for the QR reset.";
}

function QrResetForm({
  sevadarName,
  submit,
  close,
}: {
  sevadarName: string;
  submit: (body: QrResetRequest) => Promise<unknown>;
  close: () => void;
}) {
  const baseId = React.useId();
  const [code, setCode] = React.useState<ReasonCode | null>(null);
  const [text, setText] = React.useState("");
  const { message, submitting, run, reject, clearProblem } = useDialogSubmit(
    "Reset QR code cannot be completed because the server did not answer. Check the connection, then try again.",
  );

  async function confirm() {
    if (submitting) return;
    const request = requestFor(code, text);
    if (typeof request === "string") {
      reject(request);
      return;
    }
    if (await run(() => submit(request))) {
      feedback.success(
        `${sevadarName}'s QR code is reset. Print the new card.`,
      );
      close();
    }
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>Reset the QR code for {sevadarName}?</DialogTitle>
        <DialogDescription className="text-[var(--ink-soft)]">
          The current card will stop working at check-in. A new card with a new
          QR code will be ready to print.
        </DialogDescription>
      </DialogHeader>
      <ReasonChoices
        name={`${baseId}-reason`}
        value={code}
        onChange={(next) => {
          setCode(next);
          clearProblem();
        }}
        disabled={submitting}
      />
      {code === "OTHER" && (
        <ReasonField
          id={`${baseId}-text`}
          value={text}
          onChange={(next) => {
            setText(next);
            clearProblem();
          }}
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
          {submitting ? "Working…" : "Reset QR code"}
        </Button>
      </DialogFooter>
    </>
  );
}

function ReasonChoices({
  name,
  value,
  onChange,
  disabled,
}: {
  name: string;
  value: ReasonCode | null;
  onChange: (code: ReasonCode) => void;
  disabled: boolean;
}) {
  return (
    <fieldset className="m-0 grid gap-1 border-0 p-0" disabled={disabled}>
      <legend className="mb-1.5 text-sm font-medium">
        Why are you resetting the QR code?
      </legend>
      {REASON_CODES.map((code) => (
        <label
          key={code}
          className="flex min-h-9 cursor-pointer items-center gap-2.5 text-sm"
        >
          <input
            type="radio"
            name={name}
            value={code}
            checked={value === code}
            onChange={() => onChange(code)}
            className="size-4 accent-primary"
          />
          {QR_RESET_REASON_LABEL[code]}
        </label>
      ))}
    </fieldset>
  );
}
