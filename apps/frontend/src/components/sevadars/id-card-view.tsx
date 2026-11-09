"use client";

/**
 * The sevadar's card drawn like the printed card slot: the front on the left,
 * the back on the right, the status in plain words underneath, and a greyed
 * look for a card that no longer works at check-in. Element positions follow
 * draw_card in apps/backend/app/services/id_card_paper_pdf.py (see globals.css).
 */
import * as React from "react";
import Image from "next/image";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { fileUrl } from "@/lib/api";
import type { CardHistory } from "@/lib/api-types";
import type { CardStatusTag } from "@/lib/id-card-labels";
import { formatDisplayDateTime } from "@/lib/utils";
import {
  QrTile,
  QrToggle,
  useQrReveal,
  type QrCard,
  type QrReveal,
} from "./id-card-qr";

export type PrintedText = CardHistory["card_face"];
type LastUsed = { at: string | null | undefined; timeZone: string };

const RETURN_LINES = 3;

/**
 * draw_card shrinks long text to fit its cell, down to a floor size. The
 * screen has no PDF font metrics, so it scales by length against the number
 * of characters that fit at full size; the ellipsis in globals.css is the
 * last guard.
 */
function fit(
  text: string,
  fullSizeChars: number,
  floor: number,
  property = "--fit",
) {
  const scale = Math.min(1, fullSizeChars / Math.max(text.length, 1));
  return {
    [property]: Math.max(floor, scale).toFixed(3),
  } as React.CSSProperties;
}

function Caption({ id, children }: { id: string; children: React.ReactNode }) {
  return (
    <span id={id} className="id-card-view__caption">
      {children}
    </span>
  );
}

function CardPhoto({ src, name }: { src: string | undefined; name: string }) {
  const [failedSrc, setFailedSrc] = React.useState<string | null>(null);
  if (!src || failedSrc === src) {
    return (
      <span className="id-card-face__photo id-card-face__photo--none">
        <span>No photo</span>
      </span>
    );
  }
  return (
    <span className="id-card-face__photo">
      <Image
        src={src}
        alt={`Photo of ${name}`}
        width={240}
        height={240}
        unoptimized
        onError={() => setFailedSrc(src)}
      />
    </span>
  );
}

function CardFront({
  name,
  photoUrl,
  printed,
  reveal,
  qrAlt,
}: {
  name: string;
  photoUrl: string | null | undefined;
  printed: PrintedText;
  reveal: QrReveal;
  qrAlt: string;
}) {
  const captionId = React.useId();
  return (
    <div className="id-card-view__side">
      <figure className="id-card-view__figure" aria-labelledby={captionId}>
        <div className="id-card-face id-card-face--front">
          <span
            className="id-card-face__centre"
            style={fit(printed.centre_name, 20, 0.57)}
          >
            <span className="id-card-face__role">{printed.sos_label}</span>
            {printed.centre_name}
          </span>
          <CardPhoto src={fileUrl(photoUrl)} name={name} />
          <QrTile reveal={reveal} alt={qrAlt} />
          <span
            className="id-card-face__name"
            style={{
              ...fit(name, 29, 0.57),
              ...fit(name, 22, 0.57, "--fit-narrow"),
            }}
          >
            {name}
          </span>
        </div>
      </figure>
      <div className="id-card-view__under">
        <Caption id={captionId}>Front</Caption>
        <QrToggle reveal={reveal} />
      </div>
    </div>
  );
}

function CardBack({
  cardId,
  printed,
}: {
  cardId: string | null;
  printed: PrintedText;
}) {
  const lines = Array.from(
    { length: RETURN_LINES },
    (_, index) => printed.return_address[index] ?? "",
  );
  const captionId = React.useId();
  const idText = cardId ?? "No card ID yet";
  return (
    <div className="id-card-view__side">
      <figure className="id-card-view__figure" aria-labelledby={captionId}>
        <div className="id-card-face id-card-face--back">
          <span className="id-card-face__id" style={fit(idText, 13, 0.53)}>
            <span className="sr-only">Card ID </span>
            <span>{idText}</span>
          </span>
          <span className="id-card-face__return">
            {lines.map((line, index) => (
              <span key={index} style={fit(line, 29, 0.6)}>
                {line}
              </span>
            ))}
          </span>
        </div>
      </figure>
      <div className="id-card-view__under">
        <Caption id={captionId}>Back</Caption>
      </div>
    </div>
  );
}

function LastUsedLine({ lastUsed }: { lastUsed: LastUsed | undefined }) {
  if (!lastUsed || lastUsed.at === undefined) return null;
  const when = lastUsed.at
    ? formatDisplayDateTime(lastUsed.at, lastUsed.timeZone)
    : null;
  return (
    <span className="id-card-view__used">
      <span>{when ? `Last used: ${when}` : "Not used yet"}</span>
      <span className="id-card-view__used-hint">
        Last check-in or check-out with this card.
      </span>
    </span>
  );
}

export function IdCardView({
  name,
  cardId,
  photoUrl,
  printed,
  tag,
  lastUsed,
  qrCard,
  canShowQr,
}: {
  name: string;
  cardId: string | null;
  photoUrl: string | null | undefined;
  printed: PrintedText;
  /** Null when there is no status to tell. */
  tag: CardStatusTag | null;
  lastUsed?: LastUsed;
  qrCard: QrCard | null;
  canShowQr: boolean;
}) {
  const reveal = useQrReveal(qrCard, canShowQr);
  const who = cardId ? `${name} (card ${cardId})` : name;
  const outOfUse = tag?.outOfUse ?? false;
  return (
    <div
      className={`id-card-view${outOfUse ? " id-card-view--out-of-use" : ""}`}
    >
      <div className="id-card-view__slot">
        <CardFront
          name={name}
          photoUrl={photoUrl}
          printed={printed}
          reveal={reveal}
          qrAlt={`Check-in QR code for ${who}`}
        />
        <CardBack cardId={cardId} printed={printed} />
      </div>
      <div className="id-card-view__meta">
        {tag && (
          <span className={`id-card-tag id-card-tag--${tag.tone}`}>
            {tag.text}
          </span>
        )}
        <LastUsedLine lastUsed={lastUsed} />
      </div>
      {reveal.error && (
        <InlineFeedback variant="info" description={reveal.error} />
      )}
    </div>
  );
}
