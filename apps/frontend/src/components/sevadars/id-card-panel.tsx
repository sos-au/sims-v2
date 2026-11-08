"use client";

/**
 * The profile's ID and QR section: the card face with its card ID, the
 * revoked-card flag, QR reset controls and the plain card history. Every
 * blocked action shows the server's own reason; the backend enforces the rules.
 */
import * as React from "react";
import Link from "next/link";
import { Icon } from "@/components/icon";
import { Avatar, Badge, type BadgeKind } from "@/components/primitives";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import {
  CardLifecycleDialog,
  type CardLifecycleAction,
} from "@/components/id-cards/card-lifecycle-dialog";
import { GuardedActions } from "@/components/id-cards/guarded-actions";
import { QrResetDialog } from "@/components/id-cards/qr-reset-dialog";
import { serverMessage } from "@/components/id-cards/server-message";
import { UndoQrResetDialog } from "@/components/id-cards/undo-qr-reset-dialog";
import { fileUrl } from "@/lib/api";
import type {
  CardHistory,
  IdCardRead,
  IdCardStatus,
  SevadarDetail,
} from "@/lib/api-types";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  LIVE_ID_CARD_STATUSES,
  historySentence,
  historySummary,
  historyWhen,
  idCardStatusLabel,
} from "@/lib/id-card-labels";
import { useAllIdCards, useCardHistory } from "@/lib/id-cards-api";

type PanelSevadar = Pick<
  SevadarDetail,
  "id" | "card_id" | "photo_url" | "current_seva"
>;
type HistoryItem = CardHistory["items"][number];

const BADGE_KIND: Partial<Record<IdCardStatus, BadgeKind>> = {
  DRAFT: "indigo",
  PRINTED: "indigo",
  DAMAGED: "indigo",
  ACTIVE: "ok",
  REVOKED: "warn",
  RETURNED: "warn",
};
const FLAG_STATUSES: readonly IdCardStatus[] = ["REVOKED", "RETURNED"];

function isLive(card: IdCardRead) {
  return LIVE_ID_CARD_STATUSES.includes(card.status);
}

function isFlagCard(card: IdCardRead) {
  return FLAG_STATUSES.includes(card.status) && !card.replaced_by_id;
}

type CardBadge = { label: string; kind: BadgeKind };

function badgeFor(
  canReadCards: boolean,
  cardsQuery: { isLoading: boolean; isError: boolean },
  current: IdCardRead | null,
): CardBadge {
  if (!canReadCards) return { label: "—", kind: "gray" };
  if (cardsQuery.isLoading) return { label: "…", kind: "gray" };
  if (cardsQuery.isError) return { label: "Unavailable", kind: "gray" };
  if (!current) return { label: "No card", kind: "gray" };
  return {
    label: idCardStatusLabel(current.status),
    kind: BADGE_KIND[current.status] ?? "gray",
  };
}

export function IdCardPanel({
  s,
  name,
  centreName,
}: {
  s: PanelSevadar;
  name: string;
  centreName: string;
}) {
  const { can } = useCurrentUser();
  const canReadCards = can("id_cards.read");
  const cardsQuery = useAllIdCards({ sevadarId: s.id }, canReadCards);
  const historyQuery = useCardHistory(s.id, canReadCards);
  const cards = cardsQuery.data ?? [];
  // The list comes newest first, so find() picks the newest match.
  const live = cards.find(isLive) ?? null;
  const newest = cards[0] ?? null;
  // Only the newest card can carry the flag; an older revoke is history.
  const flagCard = !live && newest && isFlagCard(newest) ? newest : null;
  const current = live ?? newest;
  const history = historyQuery.data ?? null;
  const detailsLoading = historyQuery.isLoading || cardsQuery.isLoading;
  const badge = badgeFor(canReadCards, cardsQuery, current);

  return (
    <div className="sevadar-profile-grid id-card-panel">
      <PanelSection title="ID Card">
        <CardFace s={s} name={name} centreName={centreName} badge={badge} />
        {flagCard && (
          <RevokedFlag
            card={flagCard}
            history={history}
            sevadarName={name}
            canRevoke={can("id_cards.revoke")}
          />
        )}
        {canReadCards && <CardLinks current={current} />}
        {can("qr_credential.reset") && (
          <QrActions
            sevadarId={s.id}
            sevadarName={name}
            history={history}
            loading={detailsLoading}
            currentStatus={live?.status ?? null}
          />
        )}
      </PanelSection>
      {canReadCards && (
        <PanelSection title="Card history">
          <CardHistoryList query={historyQuery} />
        </PanelSection>
      )}
    </div>
  );
}

function PanelSection({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div className="sevadar-profile-section" style={{ marginBottom: 22 }}>
      <div
        className="row sevadar-profile-section-heading"
        style={{ justifyContent: "space-between", marginBottom: 11 }}
      >
        <h2 className="sec" style={{ fontSize: 14 }}>
          {title}
        </h2>
      </div>
      {children}
    </div>
  );
}

const CARD_SOFT_INK = "oklch(0.8 0.02 262)";

function CardFace({
  s,
  name,
  centreName,
  badge,
}: {
  s: PanelSevadar;
  name: string;
  centreName: string;
  badge: CardBadge;
}) {
  return (
    <div className="id-card-face">
      <div className="id-card-face__head">
        <div>
          <div style={{ fontWeight: 800, fontSize: 15 }}>SIMS</div>
          <div style={{ fontSize: 10.5, color: "oklch(0.75 0.03 262)" }}>
            RSSB Australia · Sevadar
          </div>
        </div>
        <Badge kind={badge.kind}>
          <Icon name="id" /> {badge.label}
        </Badge>
      </div>
      <div className="row" style={{ gap: 14, padding: "6px 18px 20px" }}>
        <Avatar
          name={name}
          size={62}
          square
          src={fileUrl(s.photo_url)}
          tone="brand"
        />
        <div>
          <div style={{ fontWeight: 800, fontSize: 17 }}>{name}</div>
          <div style={{ fontSize: 12, color: CARD_SOFT_INK, marginTop: 3 }}>
            {s.card_id ? (
              <>
                Card ID <span className="id-card-face__id">{s.card_id}</span>
              </>
            ) : (
              "No card ID yet"
            )}
          </div>
          <div style={{ fontSize: 12, color: CARD_SOFT_INK }}>
            {centreName} · {s.current_seva?.category ?? "Sevadar"}
          </div>
        </div>
      </div>
    </div>
  );
}

function RevokedFlag({
  card,
  history,
  sevadarName,
  canRevoke,
}: {
  card: IdCardRead;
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

  return (
    <section className="id-card-flag" aria-labelledby={headingId}>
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

function CardLinks({ current }: { current: IdCardRead | null }) {
  return (
    <div className="row" style={{ gap: 8, marginTop: 12, flexWrap: "wrap" }}>
      {current && (
        <Link className="btn btn-ghost btn-sm" href={`/id-cards/${current.id}`}>
          Open register entry
        </Link>
      )}
      <Link className="btn btn-ghost btn-sm" href="/id-cards">
        All ID cards
      </Link>
    </div>
  );
}

// Until the blocked reasons and the current card arrive, a dialog could open
// for an action the server then refuses, or miss the printed-card warning.
const LOADING_NOTE = "Loading card details.";

function QrActions({
  sevadarId,
  sevadarName,
  history,
  loading,
  currentStatus,
}: {
  sevadarId: string;
  sevadarName: string;
  history: CardHistory | null;
  loading: boolean;
  currentStatus: IdCardStatus | null;
}) {
  const [dialog, setDialog] = React.useState<"reset" | "undo" | null>(null);
  const closeOn = (open: boolean) => {
    if (!open) setDialog(null);
  };
  return (
    <div className="id-card-qr-actions">
      <GuardedActions
        actions={[
          {
            key: "reset",
            label: "Reset QR code",
            blockedReason: loading
              ? LOADING_NOTE
              : history?.reset_qr_blocked_reason,
            onAction: () => setDialog("reset"),
          },
          {
            key: "undo",
            label: "Undo QR reset",
            blockedReason: loading
              ? LOADING_NOTE
              : history?.undo_qr_reset_blocked_reason,
            onAction: () => setDialog("undo"),
          },
        ]}
      />
      <QrResetDialog
        open={dialog === "reset"}
        onOpenChange={closeOn}
        sevadarId={sevadarId}
        sevadarName={sevadarName}
      />
      <UndoQrResetDialog
        open={dialog === "undo"}
        onOpenChange={closeOn}
        sevadarId={sevadarId}
        sevadarName={sevadarName}
        currentStatus={currentStatus}
      />
    </div>
  );
}

function CardHistoryList({
  query,
}: {
  query: ReturnType<typeof useCardHistory>;
}) {
  if (query.isLoading) return <p className="faint">Loading card history…</p>;
  if (query.isError) {
    return (
      <InlineFeedback
        variant="error"
        description={serverMessage(
          query.error,
          "Card history cannot be shown because the server did not answer. Reload the page, then try again.",
        )}
      />
    );
  }
  const history = query.data;
  if (!history) return null;
  return (
    <>
      <p className="id-card-history-summary">
        {historySummary(history.counts)}
      </p>
      {history.items.length > 0 && (
        <ol className="id-card-history" aria-label="Card history">
          {history.items.map((item, index) => (
            <li key={`${item.occurred_at}-${index}`}>
              <time dateTime={item.occurred_at}>
                {`${historyWhen(item.occurred_at, history.time_zone)}.`}
              </time>{" "}
              {historySentence(item)}
            </li>
          ))}
        </ol>
      )}
    </>
  );
}
