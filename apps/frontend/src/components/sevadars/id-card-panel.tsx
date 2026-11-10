"use client";

/**
 * The profile's ID and QR section, the one place for a sevadar's card: the
 * card drawn as it prints, the single-card steps, who collected the card, its
 * comments, the revoked-card flag, QR reset controls and the plain card
 * history. Every blocked action shows the server's own reason; the backend
 * enforces the rules.
 */
import * as React from "react";
import Link from "next/link";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { CardSteps } from "@/components/id-cards/card-steps";
import { CommentDialog } from "@/components/id-cards/comment-dialog";
import { GuardedActions } from "@/components/id-cards/guarded-actions";
import { RevokedFlag } from "@/components/id-cards/revoked-flag";
import { QrResetDialog } from "@/components/id-cards/qr-reset-dialog";
import { serverMessage } from "@/components/id-cards/server-message";
import { UndoQrResetDialog } from "@/components/id-cards/undo-qr-reset-dialog";
import type {
  CardHistory,
  IdCardRead,
  IdCardStatus,
  SevadarDetail,
} from "@/lib/api-types";
import { auditLogHref } from "@/lib/audit-display";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  LIVE_ID_CARD_STATUSES,
  cardStatusTag,
  historySentence,
  historySummary,
  historyWhen,
  type CardStatusTag,
} from "@/lib/id-card-labels";
import { useAllIdCards, useCardHistory } from "@/lib/id-cards-api";
import { CardDetails } from "./id-card-details";
import { IdCardView } from "./id-card-view";

type PanelSevadar = Pick<
  SevadarDetail,
  "id" | "card_id" | "centre_id" | "photo_url"
>;
type CardsQuery = ReturnType<typeof useAllIdCards>;
type HistoryQuery = ReturnType<typeof useCardHistory>;

const FLAG_STATUSES: readonly IdCardStatus[] = ["REVOKED", "RETURNED"];
const CARD_VIEW_FAILED =
  "The card cannot be shown because the server did not answer. Reload the page, then try again.";

function isLive(card: IdCardRead) {
  return LIVE_ID_CARD_STATUSES.includes(card.status);
}

function isFlagCard(card: IdCardRead) {
  return FLAG_STATUSES.includes(card.status) && !card.replaced_by_id;
}

/** The list comes newest first, so find() picks the newest match. */
function pickCards(cards: IdCardRead[]) {
  const live = cards.find(isLive) ?? null;
  // Undo QR reset leaves a newer Cancelled row that was never the operator's card.
  const newest = cards.find((card) => card.status !== "CANCELLED") ?? null;
  // Only the newest card can carry the flag; an older revoke is history.
  const flagCard = !live && newest && isFlagCard(newest) ? newest : null;
  return { live, flagCard, current: live ?? newest };
}

function plainTag(text: string): CardStatusTag {
  return { text, tone: "grey", outOfUse: false };
}

function tagFor(cardsQuery: CardsQuery, current: IdCardRead | null) {
  if (cardsQuery.isError) return plainTag("Card status not available");
  if (!current) return plainTag("No card");
  return cardStatusTag(current.status);
}

export function IdCardPanel({ s, name }: { s: PanelSevadar; name: string }) {
  const { canInCentre } = useCurrentUser();
  const canReadCards = canInCentre("id_cards.read", s.centre_id);
  const canReset = canInCentre("qr_credential.reset", s.centre_id);
  const cardsQuery = useAllIdCards({ sevadarId: s.id }, canReadCards);
  const historyQuery = useCardHistory(s.id, canReadCards);
  const picks = pickCards(cardsQuery.data ?? []);

  // The card and what can be done with it on the left; its history on the right.
  return (
    <div className="sevadar-profile-grid id-card-panel">
      <div className="id-card-panel__column">
        {canReadCards && (
          <PanelSection title="ID Card" className="id-card-panel__card">
            <CardViewArea
              s={s}
              name={name}
              current={picks.current}
              cardsQuery={cardsQuery}
              historyQuery={historyQuery}
            />
          </PanelSection>
        )}
        {(canReadCards || canReset) && (
          <PanelSection title="Card details">
            <CardDetailsColumn
              s={s}
              name={name}
              picks={picks}
              canReadCards={canReadCards}
              canReset={canReset}
              loading={historyQuery.isLoading || cardsQuery.isLoading}
              history={historyQuery.data ?? null}
            />
          </PanelSection>
        )}
      </div>
      {canReadCards && (
        <div className="id-card-panel__column">
          <PanelSection title="Card history">
            <CardHistoryList query={historyQuery} />
          </PanelSection>
        </div>
      )}
    </div>
  );
}

function CardDetailsColumn({
  s,
  name,
  picks: { live, flagCard, current },
  canReadCards,
  canReset,
  loading,
  history,
}: {
  s: PanelSevadar;
  name: string;
  picks: ReturnType<typeof pickCards>;
  canReadCards: boolean;
  canReset: boolean;
  loading: boolean;
  history: CardHistory | null;
}) {
  const { canInCentre } = useCurrentUser();
  return (
    <>
      {flagCard && (
        <RevokedFlag
          card={flagCard}
          history={history}
          sevadarName={name}
          canRevoke={canInCentre("id_cards.revoke", flagCard.centre_id)}
        />
      )}
      {current && <CardDetails card={current} history={history} />}
      <CardActionGrid
        s={s}
        name={name}
        live={live}
        current={current}
        canReadCards={canReadCards}
        canReset={canReset}
        loading={loading}
        history={history}
      />
    </>
  );
}

/** Card, QR code and Go to rows; a row the role has nothing in is left out. */
function CardActionGrid({
  s,
  name,
  live,
  current,
  canReadCards,
  canReset,
  loading,
  history,
}: {
  s: PanelSevadar;
  name: string;
  live: IdCardRead | null;
  current: IdCardRead | null;
  canReadCards: boolean;
  canReset: boolean;
  loading: boolean;
  history: CardHistory | null;
}) {
  const { canInCentre } = useCurrentUser();
  const cardCentre = current?.centre_id ?? s.centre_id;
  const cardId = current?.card_id ?? s.card_id ?? null;
  const writable =
    current && canInCentre("id_cards.write", current.centre_id)
      ? current
      : null;
  if (!writable && !canReset && !canReadCards) return null;
  return (
    <div className="id-card-actions">
      {writable && (
        <CardActions
          card={writable}
          canRevoke={canInCentre("id_cards.revoke", writable.centre_id)}
          markPrintedBlocked={history?.mark_printed_blocked_reason}
        />
      )}
      {canReset && (
        <ActionRow label="QR code">
          <QrActions
            sevadarId={s.id}
            sevadarName={name}
            history={history}
            loading={loading}
            currentStatus={live?.status ?? null}
          />
        </ActionRow>
      )}
      {canReadCards && (
        <ActionRow label="Go to">
          <CardLinks
            activityHref={
              cardId && canInCentre("audit.read", cardCentre)
                ? auditLogHref("id_card", cardId)
                : null
            }
          />
        </ActionRow>
      )}
    </div>
  );
}

function PanelSection({
  title,
  className,
  children,
}: {
  title: string;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div
      className={`sevadar-profile-section${className ? ` ${className}` : ""}`}
    >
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

function CardViewArea({
  s,
  name,
  current,
  cardsQuery,
  historyQuery,
}: {
  s: PanelSevadar;
  name: string;
  current: IdCardRead | null;
  cardsQuery: CardsQuery;
  historyQuery: HistoryQuery;
}) {
  const { canInCentre } = useCurrentUser();
  if (cardsQuery.isLoading || historyQuery.isLoading) {
    return <p className="faint">Loading the card…</p>;
  }
  const history = historyQuery.data;
  if (!history) {
    return (
      <InlineFeedback
        variant="error"
        description={serverMessage(historyQuery.error, CARD_VIEW_FAILED)}
      />
    );
  }
  return (
    <IdCardView
      name={name}
      cardId={current?.card_id ?? s.card_id ?? null}
      photoUrl={current?.photo_url ?? s.photo_url}
      printed={history.card_face}
      tag={tagFor(cardsQuery, current)}
      lastUsed={
        current
          ? { at: history.last_used_at ?? null, timeZone: history.time_zone }
          : undefined
      }
      qrCard={current}
      canShowQr={
        current ? canInCentre("id_cards.read", current.centre_id) : false
      }
    />
  );
}

/** One labelled row of the actions grid; the label column lines up with the details list. */
function ActionRow({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  const labelId = React.useId();
  return (
    <div
      className="id-card-actions__row"
      role="group"
      aria-labelledby={labelId}
    >
      <span id={labelId} className="id-card-actions__label">
        {label}
      </span>
      <div className="id-card-actions__controls">{children}</div>
    </div>
  );
}

/** The single-card steps and Add comment share one row and one button rhythm. */
function CardActions({
  card,
  canRevoke,
  markPrintedBlocked,
}: {
  card: IdCardRead;
  canRevoke: boolean;
  markPrintedBlocked: string | null | undefined;
}) {
  const [commentOpen, setCommentOpen] = React.useState(false);
  return (
    <ActionRow label="Card">
      <CardSteps
        card={card}
        canWrite
        canRevoke={canRevoke}
        markPrintedBlocked={markPrintedBlocked}
        extraActions={[
          {
            key: "comment",
            label: "Add comment",
            blockedReason: null,
            onAction: () => setCommentOpen(true),
          },
        ]}
      />
      <CommentDialog
        open={commentOpen}
        onOpenChange={setCommentOpen}
        cards={[card]}
        onDone={() => undefined}
      />
    </ActionRow>
  );
}

function CardLinks({ activityHref }: { activityHref: string | null }) {
  return (
    <div className="id-card-links">
      <Link className="btn btn-ghost btn-sm" href="/id-cards">
        ID Cards
      </Link>
      {activityHref && (
        <Link className="btn btn-ghost btn-sm" href={activityHref}>
          Card activity log
        </Link>
      )}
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
    <>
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
    </>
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
