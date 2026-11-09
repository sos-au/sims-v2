"use client";

import * as React from "react";
import type { IdCardRead, SevadarDetail } from "@/lib/api-types";
import { LIVE_ID_CARD_STATUSES } from "@/lib/id-card-labels";
import { BulkTransitionDialog, type BulkKind } from "./bulk-transition-dialog";
import { GuardedActions, type GuardedAction } from "./guarded-actions";
import { MarkPrintedDialog } from "./mark-printed-dialog";

type Step = "PRINTED" | BulkKind;
type SevadarStatus = SevadarDetail["status"];

export const REVOKE_EXPLANATION =
  "Revoking turns off this card's QR code at check-in. The sevadar keeps the same card ID. You can reinstate the card or issue a new card later.";

const GROUP = "Change status";

/**
 * The server refuses Mark printed for a sevadar who is not Active. The card
 * rows carry no reason for it, so the screen repeats the server's own words.
 */
export function markPrintedBlockedReason(
  card: Pick<
    IdCardRead,
    "sevadar_first_name" | "sevadar_last_name" | "card_id"
  >,
  sevadarStatus: SevadarStatus | null | undefined,
): string | null {
  if (!sevadarStatus || sevadarStatus === "Active") return null;
  const name =
    [card.sevadar_first_name, card.sevadar_last_name]
      .map((part) => (part ?? "").trim())
      .filter(Boolean)
      .join(" ") || "This sevadar";
  const label = card.card_id
    ? `${name} (card ${card.card_id})`
    : `${name} (no card ID yet)`;
  return `Mark printed cannot be completed because ${label} is not Active. Change ${name}'s status to Active on the profile, then try again.`;
}

function stepActions(
  card: IdCardRead,
  rights: { canWrite: boolean; canRevoke: boolean },
  markBlocked: string | null,
  open: (step: Step) => void,
): GuardedAction[] {
  const step = (key: Step, label: string, blocked: string | null = null) => ({
    key,
    label,
    group: GROUP,
    blockedReason: blocked,
    onAction: () => open(key),
  });
  const actions: GuardedAction[] = [];
  if (rights.canWrite && card.status === "DRAFT") {
    actions.push(step("PRINTED", "Mark printed", markBlocked));
  }
  if (rights.canWrite && card.status === "PRINTED") {
    actions.push(step("ACTIVE", "Given to sevadar"));
  }
  if (rights.canRevoke && LIVE_ID_CARD_STATUSES.includes(card.status)) {
    actions.push(step("REVOKED", "Revoke card"));
  }
  return actions;
}

/** Mark printed, Given to sevadar and Revoke card for one sevadar's card. */
export function CardSteps({
  card,
  canWrite,
  canRevoke,
  sevadarStatus,
}: {
  card: IdCardRead;
  canWrite: boolean;
  canRevoke: boolean;
  sevadarStatus: SevadarStatus | null | undefined;
}) {
  const [open, setOpen] = React.useState<Step | null>(null);
  const markBlocked = markPrintedBlockedReason(card, sevadarStatus);
  const actions = stepActions(
    card,
    { canWrite, canRevoke },
    markBlocked,
    setOpen,
  );
  if (actions.length === 0) return null;
  const close = (next: boolean) => {
    if (!next) setOpen(null);
  };
  return (
    <div className="id-card-steps">
      <GuardedActions actions={actions} />
      {actions.some((action) => action.key === "REVOKED") && (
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
