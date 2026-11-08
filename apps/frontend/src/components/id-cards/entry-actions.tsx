"use client";

import * as React from "react";
import type { IdCardDetail } from "@/lib/api-types";
import { LIVE_ID_CARD_STATUSES } from "@/lib/id-card-labels";
import { BulkTransitionDialog, type BulkKind } from "./bulk-transition-dialog";
import { MarkPrintedDialog } from "./mark-printed-dialog";

type Step = "PRINTED" | BulkKind;

export const REVOKE_EXPLANATION =
  "Revoking turns off this card's QR code at check-in. The sevadar keeps the same card ID. You can reinstate the card or issue a new card later.";

function stepsFor(card: IdCardDetail, canWrite: boolean, canRevoke: boolean) {
  const steps: Array<{ step: Step; label: string; danger?: boolean }> = [];
  if (canWrite && card.status === "DRAFT") {
    steps.push({ step: "PRINTED", label: "Mark printed" });
  }
  if (canWrite && card.status === "PRINTED") {
    steps.push({ step: "ACTIVE", label: "Given to sevadar" });
  }
  if (canRevoke && LIVE_ID_CARD_STATUSES.includes(card.status)) {
    steps.push({ step: "REVOKED", label: "Revoke card", danger: true });
  }
  return steps;
}

export function EntryActions({
  card,
  canWrite,
  canRevoke,
}: {
  card: IdCardDetail;
  canWrite: boolean;
  canRevoke: boolean;
}) {
  const [open, setOpen] = React.useState<Step | null>(null);
  const steps = stepsFor(card, canWrite, canRevoke);
  if (steps.length === 0) return null;
  const close = (next: boolean) => {
    if (!next) setOpen(null);
  };
  const revokable = steps.some((s) => s.step === "REVOKED");
  return (
    <section
      className="card card-pad entry-actions"
      aria-labelledby="entry-actions-heading"
    >
      <h2 id="entry-actions-heading">Update status</h2>
      <div className="entry-actions__buttons">
        {steps.map(({ step, label, danger }) => (
          <button
            key={step}
            type="button"
            className={danger ? "btn btn-ghost" : "btn btn-primary"}
            onClick={() => setOpen(step)}
          >
            {label}
          </button>
        ))}
      </div>
      {revokable && <p className="faint">{REVOKE_EXPLANATION}</p>}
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
    </section>
  );
}
