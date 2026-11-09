"use client";

/**
 * The printed QR code on the card view. It stays covered until the operator
 * asks for it; the server records each time it is shown. The box itself is
 * the control, so the same button keeps focus while the cover turns into
 * the code and back.
 */
import * as React from "react";
import Image from "next/image";
import { InfoIcon, Loader2Icon } from "lucide-react";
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

/** locked: the role may not see the code, or there is no card to show it for. */
export type QrState = "locked" | "covered" | "loading" | "shown" | "error";

export type QrReveal = {
  boxId: string;
  state: QrState;
  toggle: () => void;
  src: string | null;
  error: string | null;
  /** What the box says to a screen reader after the last change. */
  announcement: string;
};

function qrState(
  allowed: boolean,
  shown: boolean,
  failed: boolean,
  src: string | null,
): QrState {
  if (!allowed) return "locked";
  if (!shown) return "covered";
  if (failed) return "error";
  return src ? "shown" : "loading";
}

const ANNOUNCEMENTS: Record<QrState, string> = {
  locked: "",
  covered: "",
  loading: "Loading QR code.",
  shown: "QR code shown.",
  error: "",
};

export function useQrReveal(card: QrCard | null, canShow: boolean): QrReveal {
  const boxId = React.useId();
  // Kept per card, so a new card after a reset starts covered again.
  const [shownFor, setShownFor] = React.useState<string | null>(null);
  const [hidden, setHidden] = React.useState(false);
  const allowed = canShow && card !== null;
  const shown = allowed && shownFor === card.id;
  const qr = useIdCardQrImage(card?.id ?? null, shown);
  const src = useBlobDataUrl(shown ? qr.data : undefined);
  const state = qrState(
    allowed,
    shown,
    shown && qr.isError,
    shown ? src : null,
  );
  return {
    boxId,
    state,
    toggle: () => {
      if (state === "loading" || !card) return;
      setHidden(shown);
      setShownFor(shown ? null : card.id);
    },
    src: state === "shown" ? src : null,
    error: state === "error" ? serverMessage(qr.error, QR_FAILED) : null,
    announcement:
      state === "covered" && hidden ? "QR code hidden." : ANNOUNCEMENTS[state],
  };
}

const BUTTON_NAME: Record<Exclude<QrState, "locked">, string> = {
  covered: "Show QR code",
  loading: "Loading QR code",
  shown: "Hide QR code",
  error: "Hide QR code",
};

function CoverContent({ state }: { state: QrState }) {
  if (state === "loading") {
    return (
      <>
        <Loader2Icon className="id-card-face__qr-spinner" aria-hidden="true" />
        <span>Loading</span>
      </>
    );
  }
  return (
    <>
      <Icon name="qr" aria-hidden="true" />
      {/* "QR code" stays on one line when the small box wraps the label. */}
      <span>{state === "locked" ? "QR code hidden" : "Show QR\u00a0code"}</span>
    </>
  );
}

export function QrBox({ reveal, alt }: { reveal: QrReveal; alt: string }) {
  const { state } = reveal;
  const revealed = state === "shown" || state === "error";
  return (
    <span id={reveal.boxId} className="id-card-face__qr" data-state={state}>
      {reveal.src && (
        <Image
          className="id-card-face__qr-image"
          src={reveal.src}
          alt={alt}
          width={240}
          height={240}
          unoptimized
        />
      )}
      {state === "error" && (
        <span className="id-card-face__qr-problem">
          <InfoIcon aria-hidden="true" />
          <span className="sr-only">QR code not shown</span>
        </span>
      )}
      {/* The button names the covered state; only the locked cover is read. */}
      <span
        className="id-card-face__qr-cover"
        aria-hidden={state === "locked" ? undefined : "true"}
      >
        <CoverContent state={revealed ? "covered" : state} />
      </span>
      {state !== "locked" && (
        <button
          type="button"
          className="id-card-face__qr-toggle"
          aria-label={BUTTON_NAME[state]}
          aria-controls={reveal.boxId}
          aria-busy={state === "loading" ? "true" : undefined}
          aria-disabled={state === "loading" ? "true" : undefined}
          onClick={reveal.toggle}
        >
          {revealed && (
            <span className="id-card-face__qr-badge" aria-hidden="true">
              <Icon name="eyeOff" />
              <span className="id-card-face__qr-badge-text">Hide</span>
            </span>
          )}
        </button>
      )}
      <span className="sr-only" role="status">
        {reveal.announcement}
      </span>
    </span>
  );
}
