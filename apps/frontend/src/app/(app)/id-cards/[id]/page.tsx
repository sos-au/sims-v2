"use client";

/**
 * ID-card entry — status, the revoked-card flag, status changes and history.
 */
import * as React from "react";
import Link from "next/link";
import Image from "next/image";
import { useParams } from "next/navigation";
import { Icon } from "@/components/icon";
import { Avatar, Badge } from "@/components/primitives";
import { EntryActions } from "@/components/id-cards/entry-actions";
import { RevokedFlag } from "@/components/id-cards/revoked-flag";
import { serverMessage } from "@/components/id-cards/server-message";
import {
  useCardHistory,
  useIdCard,
  useIdCardQrImage,
} from "@/lib/id-cards-api";
import type { IdCardDetail, IdCardStatus } from "@/lib/api-types";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  eventTypeLabel,
  handoverLabel,
  idCardStatusLabel,
} from "@/lib/id-card-labels";
import { auditLogHref } from "@/lib/audit-display";
import { fileUrl } from "@/lib/api";
import { formatDisplayDate, formatDisplayDateTime } from "@/lib/utils";

const FLAG_STATUSES: readonly IdCardStatus[] = ["REVOKED", "RETURNED"];

function statusKind(
  status: string,
): "ok" | "warn" | "danger" | "gray" | "indigo" {
  if (status === "ACTIVE") return "ok";
  if (status === "PRINTED") return "indigo";
  if (status === "DAMAGED") return "warn";
  if (status === "REVOKED") return "danger";
  return "gray";
}

function cardName(card: IdCardDetail): string {
  return (
    [card.sevadar_first_name, card.sevadar_last_name]
      .filter(Boolean)
      .join(" ") || "—"
  );
}

export default function IdCardDetailPage() {
  const params = useParams<{ id: string }>();
  const { can, canInCentre, isLoading: meLoading } = useCurrentUser();
  const canRead = can("id_cards.read");
  const { data: card, isLoading, error } = useIdCard(params.id, canRead);

  if (meLoading || isLoading) {
    return <div className="page fade-in empty">Loading…</div>;
  }
  if (!canRead) {
    return (
      <div className="page fade-in">
        <p className="subtitle">
          This ID card cannot be shown because your role does not allow you to
          see ID cards. Ask your administrator for access.
        </p>
      </div>
    );
  }
  if (!card) {
    return (
      <div className="page fade-in">
        <div className="empty card card-pad" role="alert">
          {serverMessage(
            error,
            "This ID card cannot be shown because the server did not answer. Check the connection, then try again.",
          )}
          <br />
          <Link href="/id-cards">Back to register</Link>
        </div>
      </div>
    );
  }
  return (
    <div className="page fade-in" style={{ maxWidth: 860 }}>
      <Link
        href="/id-cards"
        className="row"
        style={{
          gap: 6,
          fontSize: 12.5,
          color: "var(--ink-mute)",
          marginBottom: 16,
        }}
      >
        <Icon name="chevLeft" style={{ width: 14, height: 14 }} /> ID-card
        register
      </Link>
      <EntryHeader
        card={card}
        showAudit={canInCentre("audit.read", card.centre_id)}
      />
      <EntrySummary card={card} />
      <ClosedCardNotice
        card={card}
        canRevoke={canInCentre("id_cards.revoke", card.centre_id)}
        canRead={canRead}
      />
      <PrintedQr card={card} canRead={canRead} />
      <EntryActions
        card={card}
        canWrite={canInCentre("id_cards.write", card.centre_id)}
        canRevoke={canInCentre("id_cards.revoke", card.centre_id)}
      />
      <EventHistory card={card} />
    </div>
  );
}

function EntryHeader({
  card,
  showAudit,
}: {
  card: IdCardDetail;
  showAudit: boolean;
}) {
  const name = cardName(card);
  return (
    <div
      className="row"
      style={{ gap: 14, alignItems: "center", marginBottom: 20 }}
    >
      <Avatar name={name} size={48} square src={fileUrl(card.photo_url)} />
      <div style={{ flex: 1 }}>
        <h1 style={{ margin: 0, fontSize: 22, fontWeight: 750 }}>{name}</h1>
        <div className="faint" style={{ fontSize: 13 }}>
          <code>{card.card_id}</code>
          {" · "}
          <Link href={`/sevadars/${card.sevadar_id}`}>Open sevadar</Link>
        </div>
      </div>
      <Badge kind={statusKind(card.status)}>
        {idCardStatusLabel(card.status)}
      </Badge>
      {showAudit && (
        <Link
          className="btn btn-ghost btn-sm"
          href={auditLogHref("id_card", card.card_id)}
        >
          <Icon name="history" style={{ width: 15, height: 15 }} /> Audit trail
        </Link>
      )}
    </div>
  );
}

function SummaryItem({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <div className="faint" style={{ fontSize: 11.5 }}>
        {label}
      </div>
      <div>{children}</div>
    </div>
  );
}

function EntrySummary({ card }: { card: IdCardDetail }) {
  const handedOn = formatDisplayDate(card.handed_over_at);
  return (
    <div
      className="card card-pad"
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
        gap: 14,
        marginBottom: 20,
      }}
    >
      <SummaryItem label="Issued">
        {formatDisplayDate(card.issued_at) ?? "—"}
      </SummaryItem>
      <SummaryItem label="Collected by">
        {card.handed_to
          ? `${handoverLabel(card.handed_to)}${handedOn ? ` · ${handedOn}` : ""}`
          : "—"}
      </SummaryItem>
      <SummaryItem label="Comments">{card.comments || "—"}</SummaryItem>
    </div>
  );
}

function ClosedCardNotice({
  card,
  canRevoke,
  canRead,
}: {
  card: IdCardDetail;
  canRevoke: boolean;
  canRead: boolean;
}) {
  const needsFlag = FLAG_STATUSES.includes(card.status) && !card.replaced_by_id;
  const history = useCardHistory(card.sevadar_id, canRead && needsFlag);
  if (!FLAG_STATUSES.includes(card.status)) return null;
  if (card.replaced_by_id) {
    return (
      <p className="card card-pad entry-flag" style={{ margin: "0 0 20px" }}>
        A newer card was issued for this sevadar.{" "}
        <Link href={`/id-cards/${card.replaced_by_id}`}>
          Open the newer card
        </Link>
      </p>
    );
  }
  return (
    <div className="entry-flag">
      <RevokedFlag
        card={card}
        history={history.data ?? null}
        sevadarName={cardName(card)}
        canRevoke={canRevoke}
      />
    </div>
  );
}

function PrintedQr({
  card,
  canRead,
}: {
  card: IdCardDetail;
  canRead: boolean;
}) {
  const qrImage = useIdCardQrImage(card.id, canRead);
  const qrImageUrl = React.useMemo(
    () => (qrImage.data ? URL.createObjectURL(qrImage.data) : null),
    [qrImage.data],
  );
  React.useEffect(() => {
    return () => {
      if (qrImageUrl) URL.revokeObjectURL(qrImageUrl);
    };
  }, [qrImageUrl]);
  const message = serverMessage(
    qrImage.error,
    "The printed QR code cannot be shown because the server did not answer. Check the connection, then try again.",
  );
  return (
    <section
      className="card card-pad"
      aria-labelledby="printed-qr-heading"
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
        gap: 18,
        alignItems: "center",
        marginBottom: 20,
      }}
    >
      <div
        style={{
          display: "grid",
          placeItems: "center",
          minHeight: 180,
          background: "var(--paper-2)",
          border: "1px solid var(--line-soft)",
        }}
      >
        {qrImageUrl ? (
          <Image
            src={qrImageUrl}
            alt={`Check-in QR for ${cardName(card)}`}
            width={180}
            height={180}
            unoptimized
            style={{ display: "block", maxWidth: "100%", height: "auto" }}
          />
        ) : (
          <p
            className="faint"
            role={qrImage.isError ? "alert" : undefined}
            style={{ margin: 16, textAlign: "center", fontSize: 13 }}
          >
            {qrImage.isLoading ? "Loading…" : message}
          </p>
        )}
      </div>
      <div>
        <h2 id="printed-qr-heading" style={{ margin: "0 0 8px", fontSize: 16 }}>
          Printed card QR
        </h2>
        <p
          className="faint"
          style={{ margin: 0, fontSize: 13, lineHeight: 1.5 }}
        >
          The QR code exactly as it was printed on this card.
        </p>
      </div>
    </section>
  );
}

function EventHistory({ card }: { card: IdCardDetail }) {
  const events = card.events ?? [];
  return (
    <div className="card card-pad">
      <h2 className="sec" style={{ marginBottom: 12 }}>
        Event history
      </h2>
      {events.length === 0 && (
        <p className="faint" style={{ margin: 0 }}>
          No events recorded.
        </p>
      )}
      <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
        {events.map((ev, i) => (
          <li
            key={ev.id}
            style={{
              padding: "8px 0",
              borderBottom:
                i === events.length - 1 ? "none" : "1px solid var(--line-soft)",
              fontSize: 13,
            }}
          >
            <strong>{eventTypeLabel(ev.event_type)}</strong>
            <span className="faint">
              {" "}
              · {formatDisplayDateTime(ev.occurred_at) ?? "—"}
            </span>
            {ev.reason ? (
              <div className="faint" style={{ fontSize: 11.5, marginTop: 2 }}>
                {ev.reason}
              </div>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}
