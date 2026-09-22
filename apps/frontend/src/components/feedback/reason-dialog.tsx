"use client";

import { useState } from "react";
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
import { normalizeApiError, type UserFeedbackError } from "@/lib/api-error";

type Props = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  reasonLabel?: string;
  placeholder?: string;
  minLength?: number;
  confirmLabel?: string;
  cancelLabel?: string;
  pending?: boolean;
  onConfirm: (reason: string) => void | Promise<void>;
};

export function ReasonDialog({
  open,
  onOpenChange,
  title,
  description,
  reasonLabel = "Reason",
  placeholder = "Explain this change",
  minLength = 1,
  confirmLabel = "Continue",
  cancelLabel = "Cancel",
  pending = false,
  onConfirm,
}: Props) {
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<UserFeedbackError | null>(null);
  const busy = pending || submitting;

  const handleOpenChange = (nextOpen: boolean) => {
    if (!nextOpen && busy) return;
    if (nextOpen) {
      setReason("");
      setSubmitting(false);
      setError(null);
    }
    onOpenChange(nextOpen);
  };

  const handleConfirm = async () => {
    if (busy) return;
    const trimmedReason = reason.trim();
    if (trimmedReason.length < minLength) {
      setError({
        title: `${reasonLabel} required`,
        description: `Enter at least ${minLength} character${minLength === 1 ? "" : "s"} to continue.`,
        retryable: false,
      });
      return;
    }

    setError(null);
    setSubmitting(true);
    try {
      await onConfirm(trimmedReason);
      onOpenChange(false);
    } catch (caught) {
      setError(
        normalizeApiError(caught, {
          title: "Could not complete this action",
          description: "Try again without closing this dialog.",
        }),
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent showCloseButton={!busy}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <label
          className="grid gap-2 text-sm font-medium"
          htmlFor="feedback-reason"
        >
          {reasonLabel}
          <textarea
            id="feedback-reason"
            value={reason}
            placeholder={placeholder}
            onChange={(event) => setReason(event.target.value)}
            disabled={busy}
            rows={4}
            className="min-h-24 rounded-lg border border-input bg-background px-3 py-2 text-sm font-normal outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
          />
        </label>
        {error && (
          <InlineFeedback
            variant="error"
            title={error.title}
            description={error.description}
            fieldErrors={error.fieldErrors}
          />
        )}
        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            onClick={() => onOpenChange(false)}
            disabled={busy}
          >
            {cancelLabel}
          </Button>
          <Button
            type="button"
            onClick={() => void handleConfirm()}
            disabled={busy}
          >
            {busy ? "Working…" : confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
