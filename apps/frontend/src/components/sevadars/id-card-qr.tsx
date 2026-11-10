"use client";

/**
 * The printed QR code on the card view. It stays covered until the operator
 * asks for it; the server records each time it is shown. The covered box is
 * the control. Once shown, nothing sits on the code: the Hide QR code button
 * on the caption line under the front face covers it again.
 */
import * as React from "react";
import Image from "next/image";
import { Loader2Icon } from "lucide-react";
import { Icon } from "@/components/icon";
import type { IdCardStatus } from "@/lib/api-types";
import { useIdCardQrImage } from "@/lib/id-cards-api";
import { QrImageError } from "@/lib/qr-image-error";

export type QrCard = {
  id: string;
  card_id?: string | null;
  status?: IdCardStatus;
  download_format?: string | null;
};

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

/**
 * locked: the role may not see the code, or there is no card.
 * unprinted: no QR code was printed for the card, so there is nothing to show.
 */
export type QrState =
  "locked" | "unprinted" | "covered" | "loading" | "shown" | "error";

export type QrMessage = { text: string; tone: "info" | "error" };

export type QrReveal = {
  boxId: string;
  state: QrState;
  /** The box button: show, hide or try again, by state. */
  press: () => void;
  /** The caption-line button; focus goes back to the box. */
  hide: () => void;
  src: string | null;
  message: QrMessage | null;
  /** What the box says to a screen reader after the last change. */
  announcement: string;
};

type QrQuery = ReturnType<typeof useIdCardQrImage>;

// The server keeps a QR code only for a card that was downloaded for print.
function neverPrinted(card: QrCard): boolean {
  return card.status === "DRAFT" && !card.download_format;
}

function isNotPrintedRefusal(error: unknown): boolean {
  return error instanceof QrImageError && error.status === 404;
}

function qrState(
  card: QrCard | null,
  canShow: boolean,
  shown: boolean,
  qr: QrQuery,
  src: string | null,
): QrState {
  if (!canShow || !card) return "locked";
  if (neverPrinted(card)) return "unprinted";
  if (!shown) return "covered";
  if (qr.isError && isNotPrintedRefusal(qr.error)) return "unprinted";
  if (qr.isError && !qr.isFetching) return "error";
  return src ? "shown" : "loading";
}

function qrMessage(state: QrState, qr: QrQuery): QrMessage | null {
  if (!qr.isError) return null;
  // Only a server refusal carries a plain sentence; a lost connection does not.
  const text = qr.error instanceof QrImageError ? qr.error.message : QR_FAILED;
  if (state === "error") return { text, tone: "error" };
  if (state === "unprinted") return { text, tone: "info" };
  return null;
}

const ANNOUNCEMENTS: Record<QrState, string> = {
  locked: "",
  unprinted: "",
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
  const shown =
    canShow && card !== null && !neverPrinted(card) && shownFor === card.id;
  const qr = useIdCardQrImage(card?.id ?? null, shown);
  const src = useBlobDataUrl(shown ? qr.data : undefined);
  const state = qrState(card, canShow, shown, qr, src);
  const setShown = (next: boolean) => {
    setHidden(!next);
    setShownFor(next && card ? card.id : null);
  };
  return {
    boxId,
    state,
    press: () => {
      if (state === "covered") setShown(true);
      if (state === "shown") setShown(false);
      if (state === "error") void qr.refetch();
    },
    hide: () => {
      setShown(false);
      // The box button stays mounted, so focus can move before the re-render.
      document
        .getElementById(boxId)
        ?.querySelector<HTMLButtonElement>("button")
        ?.focus();
    },
    src: state === "shown" ? src : null,
    message: shown ? qrMessage(state, qr) : null,
    announcement:
      state === "covered" && hidden ? "QR code hidden." : ANNOUNCEMENTS[state],
  };
}

type CoverState = Exclude<QrState, "shown">;

// The short words fit the small box at 13px; a large face has room for all.
const LABELS: Record<CoverState, { short: string; long: string }> = {
  locked: { short: "Hidden", long: "QR code hidden" },
  unprinted: { short: "Not printed", long: "Not printed" },
  covered: { short: "Show", long: "Show QR code" },
  // "Loading QR code" fills a phone box edge to edge; the button name says it.
  loading: { short: "Loading", long: "Loading" },
  error: { short: "Retry", long: "Try again" },
};

const BUTTON_NAME: Record<Exclude<QrState, "locked" | "unprinted">, string> = {
  covered: "Show QR code",
  loading: "Loading QR code",
  shown: "Hide QR code",
  error: "Try again to show the QR code",
};

function boxName(state: QrState): string | undefined {
  if (state === "locked") return "QR code hidden";
  if (state === "unprinted") {
    return "QR code not shown because the card is not printed yet";
  }
  return undefined;
}

function CoverIcon({ state }: { state: CoverState }) {
  if (state === "loading") {
    return (
      <Loader2Icon className="id-card-face__qr-spinner" aria-hidden="true" />
    );
  }
  return (
    <Icon name={state === "error" ? "warning" : "qr"} aria-hidden="true" />
  );
}

function CoverContent({ state }: { state: CoverState }) {
  const { short, long } = LABELS[state];
  return (
    <>
      <CoverIcon state={state} />
      {short === long ? (
        <span className="id-card-face__qr-label">{short}</span>
      ) : (
        <>
          <span className="id-card-face__qr-label id-card-face__qr-label--short">
            {short}
          </span>
          <span className="id-card-face__qr-label id-card-face__qr-label--long">
            {long}
          </span>
        </>
      )}
    </>
  );
}

export function QrBox({ reveal, alt }: { reveal: QrReveal; alt: string }) {
  const { state } = reveal;
  const name = boxName(state);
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
      {/* The box button names the other states; a box with no button is an image. */}
      <span
        className="id-card-face__qr-cover"
        role={name ? "img" : undefined}
        aria-label={name}
        aria-hidden={name ? undefined : "true"}
      >
        <CoverContent state={state === "shown" ? "covered" : state} />
      </span>
      {state !== "locked" && state !== "unprinted" && (
        <button
          type="button"
          className="id-card-face__qr-toggle"
          aria-label={BUTTON_NAME[state]}
          aria-controls={reveal.boxId}
          aria-busy={state === "loading" ? "true" : undefined}
          aria-disabled={state === "loading" ? "true" : undefined}
          // The caption-line button is the tab stop for Hide; this one keeps focus.
          tabIndex={state === "shown" ? -1 : undefined}
          onClick={reveal.press}
        />
      )}
      <span className="sr-only" role="status">
        {reveal.announcement}
      </span>
    </span>
  );
}

/** Hide QR code on the caption line, under the QR column, never over the code. */
export function QrHideButton({ reveal }: { reveal: QrReveal }) {
  if (reveal.state !== "shown") return null;
  return (
    <button
      type="button"
      className="id-card-view__hide"
      aria-controls={reveal.boxId}
      onClick={reveal.hide}
    >
      Hide QR code
    </button>
  );
}
