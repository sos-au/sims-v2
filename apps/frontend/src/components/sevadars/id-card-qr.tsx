"use client";

/**
 * The printed QR code on the card view. It stays covered until the operator
 * asks for it; the server records each time it is shown.
 */
import * as React from "react";
import Image from "next/image";
import { Icon } from "@/components/icon";
import { serverMessage } from "@/components/id-cards/server-message";
import { useIdCardQrImage } from "@/lib/id-cards-api";

export type QrCard = { id: string; card_id?: string | null };

const QR_FAILED =
  "Show QR code cannot be completed because the server did not answer. Check the connection, then try again.";

/** A data URL needs no revoking, so a remount in development cannot break it. */
function useBlobDataUrl(blob: Blob | undefined): string | null {
  const [read, setRead] = React.useState<{ blob: Blob; url: string } | null>(
    null,
  );
  React.useEffect(() => {
    if (!blob) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        setRead({ blob, url: reader.result });
      }
    };
    reader.readAsDataURL(blob);
    return () => {
      reader.onload = null;
    };
  }, [blob]);
  return read && read.blob === blob ? read.url : null;
}

export type QrReveal = {
  tileId: string;
  /** The role may see the QR code and there is a card to show it for. */
  allowed: boolean;
  shown: boolean;
  toggle: () => void;
  src: string | null;
  note: string;
  error: string | null;
};

export function useQrReveal(card: QrCard | null, canShow: boolean): QrReveal {
  const tileId = React.useId();
  // Kept per card, so a new card after a reset starts covered again.
  const [shownFor, setShownFor] = React.useState<string | null>(null);
  const allowed = canShow && card !== null;
  const shown = allowed && shownFor === card.id;
  const qr = useIdCardQrImage(card?.id ?? null, shown);
  const src = useBlobDataUrl(shown ? qr.data : undefined);
  let note = "QR code hidden";
  if (shown && qr.isLoading) note = "Loading QR code…";
  if (shown && qr.isError) note = "No QR code to show";
  return {
    tileId,
    allowed,
    shown,
    toggle: () => setShownFor(shown || !card ? null : card.id),
    src: shown ? src : null,
    note,
    error: shown && qr.isError ? serverMessage(qr.error, QR_FAILED) : null,
  };
}

export function QrTile({ reveal, alt }: { reveal: QrReveal; alt: string }) {
  return (
    <span id={reveal.tileId} className="id-card-face__qr">
      {reveal.src ? (
        <Image
          src={reveal.src}
          alt={alt}
          width={240}
          height={240}
          unoptimized
        />
      ) : (
        <span className="id-card-face__qr-cover">
          <Icon name="qr" aria-hidden="true" />
          <span>{reveal.note}</span>
        </span>
      )}
    </span>
  );
}

export function QrToggle({ reveal }: { reveal: QrReveal }) {
  if (!reveal.allowed) return null;
  return (
    <button
      type="button"
      className="btn btn-ghost btn-sm id-card-view__reveal"
      aria-controls={reveal.tileId}
      onClick={reveal.toggle}
    >
      <Icon name={reveal.shown ? "eyeOff" : "eye"} aria-hidden="true" />
      {reveal.shown ? "Hide QR code" : "Show QR code"}
    </button>
  );
}
