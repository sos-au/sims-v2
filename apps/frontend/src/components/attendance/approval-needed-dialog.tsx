"use client";

/**
 * Shown when a manual attendance record needs an approver (back-dated, or over
 * the daily cap). The caller keeps its own form values; this dialog only
 * collects the reason and reports what the person chose.
 */

import * as React from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/primitives";
import { feedback } from "@/lib/feedback";
import { normalizeApiError } from "@/lib/api-error";
import type { AttendanceCreate } from "@/lib/api-types";
import {
  isReviewRequired,
  useSubmitReviewEntry,
  type ReviewRequiredDetail,
} from "@/lib/attendance-review-api";

const MIN_REASON = 5;
const MAX_REASON = 500;
export const SENT_FOR_APPROVAL_MESSAGE =
  "Sent for approval. It will show on the profile after an approver approves it.";

type DialogProps = {
  open: boolean;
  detail: ReviewRequiredDetail | null;
  onSubmit: (reason: string) => void;
  onCancel: () => void;
  pending: boolean;
  error?: string | null;
  returnFocusTo?: React.RefObject<HTMLElement | null>;
};

export function ApprovalNeededDialog({
  open,
  returnFocusTo,
  ...rest
}: DialogProps) {
  // A send in flight cannot be cancelled: a late success would reset a form
  // the person already walked away from.
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => !next && !rest.pending && rest.onCancel()}
    >
      <DialogContent showCloseButton={false} finalFocus={returnFocusTo ?? true}>
        {/* Mounted only while open, so the typed reason clears on close. */}
        <ApprovalForm {...rest} />
      </DialogContent>
    </Dialog>
  );
}

function TriggerLines({ detail }: { detail: ReviewRequiredDetail | null }) {
  if (!detail || !(detail.back_dated || detail.over_daily_cap)) return null;
  return (
    <ul className="m-0 grid list-disc gap-1 pl-5 text-sm font-medium">
      {detail.back_dated && (
        <li>This record is more than {detail.max_days_back} days old.</li>
      )}
      {detail.over_daily_cap && (
        <li>
          You have already added {detail.max_entries_per_day} manual records
          today.
        </li>
      )}
    </ul>
  );
}

function ApprovalForm({
  detail,
  onSubmit,
  onCancel,
  pending,
  error,
}: Omit<DialogProps, "open">) {
  const [reason, setReason] = React.useState("");
  const fieldId = React.useId();
  const hintId = `${fieldId}-hint`;
  const errorId = `${fieldId}-error`;
  const trimmed = reason.trim();
  const canSend = trimmed.length >= MIN_REASON && !pending;

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (canSend) onSubmit(trimmed);
  };

  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>Approval needed</DialogTitle>
        <DialogDescription>
          You appear to be adding a past attendance record, or more manual
          records than allowed today. An approver must approve this record
          before it shows on the sevadar&apos;s profile or counts in any
          attendance totals.
        </DialogDescription>
      </DialogHeader>
      <TriggerLines detail={detail} />
      <div className="grid gap-1.5">
        <Label htmlFor={fieldId}>Reason for the approver</Label>
        <Textarea
          id={fieldId}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          maxLength={MAX_REASON}
          required
          rows={3}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${hintId} ${errorId}` : hintId}
        />
        <p id={hintId} className="m-0 text-xs text-muted-foreground">
          Required. {MIN_REASON} to {MAX_REASON} characters.
        </p>
        {error && (
          <p
            id={errorId}
            role="alert"
            className="m-0 text-sm font-medium text-destructive"
          >
            {error}
          </p>
        )}
      </div>
      <DialogFooter>
        <Button
          type="button"
          variant="outline"
          onClick={onCancel}
          disabled={pending}
        >
          Cancel
        </Button>
        <Button type="submit" disabled={!canSend}>
          Send for approval
        </Button>
      </DialogFooter>
    </form>
  );
}

/**
 * Owns the dialog for one sevadar. Call `intercept` from a failed record
 * attempt: it returns true (and opens the dialog) when the failure was a
 * review-required refusal, false for any other error.
 */
export function useApprovalFlow(sevadarId: string, onSent?: () => void) {
  const submit = useSubmitReviewEntry(sevadarId);
  const [state, setState] = React.useState<{
    detail: ReviewRequiredDetail;
    body: AttendanceCreate;
  } | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [sendingNow, setSendingNow] = React.useState(false);
  const sending = React.useRef(false);
  const opener = React.useRef<HTMLElement | null>(null);
  const wasOpen = React.useRef(false);

  // The opener is disabled while the record request runs, so the dialog's own
  // focus return can miss it; focus it once the dialog is gone.
  React.useEffect(() => {
    const isOpen = state !== null;
    if (wasOpen.current && !isOpen) {
      const id = window.setTimeout(() => opener.current?.focus(), 0);
      wasOpen.current = false;
      return () => window.clearTimeout(id);
    }
    wasOpen.current = isOpen;
  }, [state]);

  const send = (reason: string) => {
    if (!state || sending.current) return;
    sending.current = true;
    setSendingNow(true);
    setError(null);
    submit.mutate(
      { ...state.body, reason },
      {
        onSuccess: () => {
          sending.current = false;
          setSendingNow(false);
          feedback.success(SENT_FOR_APPROVAL_MESSAGE);
          setState(null);
          onSent?.();
        },
        onError: (e: unknown) => {
          sending.current = false;
          setSendingNow(false);
          setError(
            normalizeApiError(e, {
              title: "Could not send for approval",
              description:
                "Could not send this record for approval. Close this message and try again.",
            }).description,
          );
        },
      },
    );
  };

  const close = () => {
    setState(null);
    setError(null);
  };

  const dialog = (
    <ApprovalNeededDialog
      open={state !== null}
      detail={state?.detail ?? null}
      onSubmit={send}
      onCancel={close}
      pending={submit.isPending || sendingNow}
      returnFocusTo={opener}
      error={error}
    />
  );

  const intercept = (
    error: unknown,
    body: AttendanceCreate,
    openerRef?: React.RefObject<HTMLElement | null>,
  ): boolean => {
    const detail = isReviewRequired(error);
    if (!detail) return false;
    opener.current = openerRef?.current ?? null;
    setError(null);
    setState({ detail, body });
    return true;
  };

  return { dialog, intercept };
}

/** Marks a record that was entered for a past day and approved later. */
export function BackDatedBadge() {
  return <Badge kind="warn">Back-dated</Badge>;
}
