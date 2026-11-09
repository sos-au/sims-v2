"use client";

import * as React from "react";
import type { CardHistory, IdCardRead } from "@/lib/api-types";
import { historyWhen, idCardStatusLabel } from "@/lib/id-card-labels";
import {
  CardLifecycleDialog,
  type CardLifecycleAction,
} from "./card-lifecycle-dialog";
import { GuardedActions } from "./guarded-actions";

type HistoryItem = CardHistory["items"][number];

export type FlagCard = Pick<
  IdCardRead,
  | "id"
  | "card_id"
  | "status"
  | "reinstate_blocked_reason"
  | "issue_new_blocked_reason"
>;

export function RevokedFlag({
  card,
  history,
  sevadarName,
  canRevoke,
}: {
  card: FlagCard;
  history: CardHistory | null;
  sevadarName: string;
  canRevoke: boolean;
}) {
  const headingId = React.useId();
  const [action, setAction] = React.useState<CardLifecycleAction>("reinstate");
  const [open, setOpen] = React.useState(false);
  const label = idCardStatusLabel(card.status);
  // Items come newest first; the first match is the close that set this status.
  const closed =
    history?.items.find((item) => item.event_type === card.status) ?? null;

  function start(next: CardLifecycleAction) {
    setAction(next);
    setOpen(true);
  }

  // Same tone as the status tag: red for Revoked, amber for Returned.
  const tone = card.status === "REVOKED" ? "danger" : "warning";
  return (
    <section
      className={`id-card-flag id-card-flag--${tone}`}
      aria-labelledby={headingId}
    >
      <h3 id={headingId}>Card {label.toLowerCase()}</h3>
      {closed && history && (
        <FlagDetails item={closed} label={label} timeZone={history.time_zone} />
      )}
      {canRevoke && (
        <>
          <GuardedActions
            actions={[
              {
                key: "reinstate",
                label: "Reinstate card",
                blockedReason: card.reinstate_blocked_reason,
                onAction: () => start("reinstate"),
              },
              {
                key: "issue-new",
                label: "Issue new card",
                blockedReason: card.issue_new_blocked_reason,
                onAction: () => start("issue-new"),
              },
            ]}
          />
          <CardLifecycleDialog
            open={open}
            onOpenChange={setOpen}
            action={action}
            cardRowId={card.id}
            cardId={card.card_id ?? null}
            sevadarName={sevadarName}
          />
        </>
      )}
    </section>
  );
}

function FlagDetails({
  item,
  label,
  timeZone,
}: {
  item: HistoryItem;
  label: string;
  timeZone: string;
}) {
  const actor = item.actor_name?.trim();
  const reason = item.reason?.trim();
  const when = historyWhen(item.occurred_at, timeZone);
  return (
    <>
      <p>
        {actor ? `${label} by ${actor} on ${when}.` : `${label} on ${when}.`}
      </p>
      {reason && <p>{`Reason: ${reason}`}</p>}
    </>
  );
}
