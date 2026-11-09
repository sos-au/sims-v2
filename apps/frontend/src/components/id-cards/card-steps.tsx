"use client";

import * as React from "react";
import type { IdCardRead } from "@/lib/api-types";
import { LIVE_ID_CARD_STATUSES } from "@/lib/id-card-labels";
import { BulkTransitionDialog, type BulkKind } from "./bulk-transition-dialog";
import { GuardedActions, type GuardedAction } from "./guarded-actions";
import { MarkPrintedDialog } from "./mark-printed-dialog";

type Step = "PRINTED" | BulkKind;

export const REVOKE_EXPLANATION =
  "Revoking turns off this card's QR code at check-in. The sevadar keeps the same card ID. You can reinstate the card or issue a new card later.";

// The server sets these to Printed; a later status keeps its own on a reprint.
const MARK_PRINTED_FROM: readonly IdCardRead["status"][] = ["DRAFT", "DAMAGED"];

function stepActions(
  card: IdCardRead,
  rights: { canWrite: boolean; canRevoke: boolean },
  markBlocked: string | null | undefined,
  open: (step: Step) => void,
): GuardedAction[] {
  const step = (
    key: Step,
    label: string,
    blocked: string | null | undefined = null,
  ): GuardedAction => ({
    key,
    label,
    blockedReason: blocked,
    tone: key === "REVOKED" ? "danger" : undefined,
    onAction: () => open(key),
  });
  const actions: GuardedAction[] = [];
  if (rights.canWrite && MARK_PRINTED_FROM.includes(card.status)) {
    actions.push(step("PRINTED", "Mark printed", markBlocked));
  }
  if (rights.canWrite && card.status === "PRINTED") {
    actions.push(step("ACTIVE", "Given to sevadar"));
  }
  // The status route needs write access as well as revoke access.
  const canRevoke = rights.canRevoke && rights.canWrite;
  if (canRevoke && LIVE_ID_CARD_STATUSES.includes(card.status)) {
    actions.push(step("REVOKED", "Revoke card"));
  }
  return actions;
}

/**
 * Mark printed, Given to sevadar and Revoke card for one sevadar's card, then
 * any other card actions that share the same row of buttons.
 */
export function CardSteps({
  card,
  canWrite,
  canRevoke,
  markPrintedBlocked,
  extraActions = [],
}: {
  card: IdCardRead;
  canWrite: boolean;
  canRevoke: boolean;
  /** The server's reason Mark printed is refused now, from the card history. */
  markPrintedBlocked: string | null | undefined;
  extraActions?: GuardedAction[];
}) {
  const [open, setOpen] = React.useState<Step | null>(null);
  const steps = stepActions(
    card,
    { canWrite, canRevoke },
    markPrintedBlocked,
    setOpen,
  );
  const actions = [...steps, ...extraActions];
  if (actions.length === 0) return null;
  const close = (next: boolean) => {
    if (!next) setOpen(null);
  };
  return (
    <div className="id-card-steps">
      <GuardedActions actions={actions} />
      {steps.some((action) => action.key === "REVOKED") && (
        <p className="id-card-steps__note">{REVOKE_EXPLANATION}</p>
      )}
      <MarkPrintedDialog
        open={open === "PRINTED"}
        onOpenChange={close}
        cards={[card]}
        onDone={() => undefined}
      />
      {(open === "ACTIVE" || open === "REVOKED") && (
        <BulkTransitionDialog
          kind={open}
          open
          onOpenChange={close}
          cards={[card]}
          onDone={() => undefined}
        />
      )}
    </div>
  );
}
