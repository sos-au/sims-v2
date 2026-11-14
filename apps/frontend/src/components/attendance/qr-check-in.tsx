"use client";

import * as React from "react";
import Image from "next/image";
import Link from "next/link";
import axios from "axios";
import { XCircleIcon } from "lucide-react";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { serverMessage } from "@/components/id-cards/server-message";
import {
  usePreviewQrCredential,
  useQrCheckIn,
  useQrCheckOut,
} from "@/lib/attendance-api";
import { fileUrl } from "@/lib/api";
import type {
  AttendanceRecord,
  CheckInGateRead,
  QrCheckInPreviewResponse,
} from "@/lib/api-types";
import { extractQrToken } from "@/lib/qr-checkin";
import { getApiErrorDetail, normalizeApiError } from "@/lib/api-error";
import { formatDisplayTime } from "@/lib/utils";

function apiDetail(error: unknown, fallback: string): string {
  return normalizeApiError(error, {
    title: fallback,
    description: fallback,
  }).description;
}

function apiStatus(error: unknown): number | undefined {
  return axios.isAxiosError(error) ? error.response?.status : undefined;
}

function formatRecordedAt(value: string | null | undefined) {
  return value ? (formatDisplayTime(value) ?? value) : "Unknown";
}

const ACTIVE_SEVA_GATE = "ACTIVE_SEVA";
const OFFICE_INSTRUCTION = "Please see the admin office.";

type Refusal = {
  heading: string;
  reasons: string[];
  instruction: string;
  centred?: boolean;
};

function isBlocking(gate: CheckInGateRead): boolean {
  return gate.status === "BLOCKED" || gate.blocks_check_in;
}

// Server sentences carry their own instruction; the alert gives it once.
function withoutInstruction(text: string): string {
  const trimmed = text.trim();
  const reason = trimmed.endsWith(OFFICE_INSTRUCTION)
    ? trimmed.slice(0, -OFFICE_INSTRUCTION.length).trim()
    : trimmed;
  return /[.!?]$/.test(reason) ? reason : `${reason}.`;
}

function gateReason(gate: CheckInGateRead): string {
  const reason = withoutInstruction(gate.detail);
  return gate.code === ACTIVE_SEVA_GATE
    ? reason
    : `${gate.label.trim()}: ${reason}`;
}

function refusalFor(
  preview: QrCheckInPreviewResponse,
  blockedGates: CheckInGateRead[],
  checkedIn: boolean,
): Refusal | null {
  if (preview.person_status === "Blocked") {
    return {
      heading: "ENTRY NOT ALLOWED",
      reasons: ["DO NOT ENTER"],
      instruction: "Please Turn Back",
      centred: true,
    };
  }
  const inactive = preview.person_status !== "Active";
  if (!inactive && (checkedIn || blockedGates.length === 0)) return null;
  const reasons = [
    ...(inactive ? ["Sevadar not Active!"] : []),
    ...blockedGates.map(gateReason),
  ];
  return {
    heading: "Attendance not recorded",
    reasons: Array.from(new Set(reasons)),
    instruction: OFFICE_INSTRUCTION,
  };
}

function serverRefusal(heading: string, message: string): Refusal {
  return {
    heading,
    reasons: [withoutInstruction(message)],
    instruction: OFFICE_INSTRUCTION,
  };
}

// One box for every refusal, built to be read at a glance in daylight.
// role="alert" reads the box's own text, so it takes no separate name.
function RefusalAlert({ refusal }: { refusal: Refusal }) {
  const instruction = (
    <strong className="qr-check-in-alert-instruction">
      {refusal.instruction}
    </strong>
  );
  return (
    <div className="qr-check-in-status" style={{ flexShrink: 0 }}>
      <div
        className={
          refusal.centred ? "qr-check-in-alert is-centred" : "qr-check-in-alert"
        }
        role="alert"
      >
        <div className="qr-check-in-alert-band">
          <XCircleIcon className="qr-check-in-alert-icon" aria-hidden="true" />
          <h1 className="qr-check-in-alert-heading">{refusal.heading}</h1>
        </div>
        <div className="qr-check-in-alert-body">
          {refusal.reasons.length === 1 ? (
            <p>
              {refusal.reasons[0]} {instruction}
            </p>
          ) : (
            <>
              <ul>
                {refusal.reasons.map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
              <p>{instruction}</p>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function GateRow({ gate }: { gate: CheckInGateRead }) {
  const blocked = gate.status === "BLOCKED" || gate.blocks_check_in;
  const passed = gate.status === "PASS";
  return (
    <li
      style={{
        display: "flex",
        gap: 9,
        alignItems: "flex-start",
        padding: "9px 0",
        borderBottom: "1px solid var(--line)",
      }}
    >
      <span
        aria-hidden="true"
        style={{
          width: 24,
          height: 24,
          borderRadius: "50%",
          display: "grid",
          placeItems: "center",
          flex: "0 0 auto",
          color: blocked
            ? "var(--danger)"
            : passed
              ? "var(--ok)"
              : "var(--ink-faint)",
          background: blocked
            ? "var(--danger-tint)"
            : passed
              ? "var(--ok-tint)"
              : "var(--surface-2)",
          fontSize: 13,
          fontWeight: 800,
        }}
      >
        {blocked ? "!" : passed ? "✓" : "i"}
      </span>
      <span style={{ minWidth: 0 }}>
        <strong style={{ display: "block", fontSize: 13 }}>{gate.label}</strong>
        <span className="faint" style={{ fontSize: 12 }}>
          {gate.detail}
        </span>
      </span>
    </li>
  );
}

type Outcome =
  | {
      kind: "success";
      action: "checkin" | "checkout";
      record: AttendanceRecord;
    }
  | { kind: "cancelled"; action: "checkin" | "checkout" }
  | {
      kind: "error";
      message: string;
      retryable: boolean;
      notFound?: boolean;
      refused?: boolean;
      fromServer: boolean;
    };

// 404 and 410 are final answers: the server's sentence is shown as sent. So is
// a refusal for no active seva: trying the same scan again cannot change it.
function isNoActiveSeva(error: unknown): boolean {
  const detail = getApiErrorDetail(error);
  return (
    typeof detail === "object" &&
    detail !== null &&
    (detail as { code?: unknown }).code === "NO_ACTIVE_SEVA"
  );
}

function requestErrorOutcome(error: unknown, fallback: string): Outcome {
  const status = apiStatus(error);
  const notFound = status === 404 || status === 410;
  const refused = isNoActiveSeva(error);
  const message = notFound
    ? serverMessage(error, fallback)
    : apiDetail(error, fallback);
  return {
    kind: "error",
    message,
    retryable: !notFound && !refused,
    notFound,
    refused,
    fromServer: message !== fallback,
  };
}

const backLinkStyle: React.CSSProperties = {
  display: "inline-flex",
  alignItems: "center",
  justifyContent: "center",
  minHeight: 48,
  color: "var(--ink-soft)",
  fontSize: 16,
  textDecoration: "underline",
  textUnderlineOffset: 3,
};

function BackToSims({
  className,
  kioskMode,
}: { className?: string; kioskMode?: boolean } = {}) {
  return (
    <Link
      className={className}
      href={kioskMode ? "/kiosk" : "/"}
      style={backLinkStyle}
    >
      {kioskMode ? "Ready for next scan" : "Back to SIMS"}
    </Link>
  );
}

function EmptyState({ kioskMode }: { kioskMode?: boolean }) {
  return (
    <div
      style={{
        display: "flex",
        flex: 1,
        minHeight: 0,
        flexDirection: "column",
      }}
    >
      <div style={{ flex: 1, paddingTop: 10 }}>
        <h1 style={{ margin: 0, fontSize: 24, lineHeight: 1.15 }}>
          Ready to scan
        </h1>
        <p style={{ margin: "8px 0 0", fontSize: 16 }}>
          Scan a sevadar card with your phone camera.
        </p>
      </div>
      <BackToSims kioskMode={kioskMode} />
    </div>
  );
}
function QrDetailsRegion({
  children,
  style,
}: {
  children: React.ReactNode;
  style?: React.CSSProperties;
}) {
  return (
    <div
      className="qr-check-in-scroll"
      role="region"
      aria-label="Sevadar details"
      style={{
        ...style,
        overflow: "hidden",
      }}
    >
      {children}
    </div>
  );
}

export function QrCheckIn({
  initialToken,
  kioskMode,
}: {
  initialToken?: string;
  kioskMode?: boolean;
}) {
  const [resolved, setResolved] =
    React.useState<QrCheckInPreviewResponse | null>(null);
  const [resolvedToken, setResolvedToken] = React.useState("");
  const [outcome, setOutcome] = React.useState<Outcome | null>(null);
  const [previewRequestToken, setPreviewRequestToken] = React.useState("");
  const {
    mutateAsync: previewMutateAsync,
    isPending: previewPending,
    isSuccess: previewSucceeded,
    data: previewData,
    isError: previewFailed,
    error: previewError,
  } = usePreviewQrCredential();
  const checkIn = useQrCheckIn();
  const checkOut = useQrCheckOut();
  const previewGenerationRef = React.useRef(0);
  const initialTokenHandled = React.useRef<string | null>(null);
  const tokenRef = React.useRef("");
  const resolveToken = React.useCallback(
    (rawValue?: string) => {
      const nextToken = extractQrToken(rawValue ?? tokenRef.current);
      if (!nextToken) return;
      tokenRef.current = nextToken;
      setResolved(null);
      setResolvedToken("");
      setOutcome(null);
      setPreviewRequestToken(nextToken);
      const requestGeneration = ++previewGenerationRef.current;
      void previewMutateAsync({ token: nextToken })
        .then((result) => {
          if (previewGenerationRef.current !== requestGeneration) return;
          setResolved(result);
          setResolvedToken(nextToken);
        })
        .catch((requestError) => {
          if (previewGenerationRef.current !== requestGeneration) return;
          setOutcome(
            requestErrorOutcome(requestError, "Could not load preview."),
          );
        });
    },
    [previewMutateAsync],
  );

  const initialTokenValue = React.useMemo(
    () => extractQrToken(initialToken ?? ""),
    [initialToken],
  );

  React.useEffect(() => {
    if (window.location.search || initialTokenValue) {
      window.history.replaceState(null, "", "/check-in");
    }
    if (
      !initialTokenValue ||
      initialTokenHandled.current === initialTokenValue
    ) {
      return;
    }
    initialTokenHandled.current = initialTokenValue;
    resolveToken(initialTokenValue);
  }, [initialTokenValue, resolveToken]);
  const previewResponse =
    previewRequestToken && previewSucceeded ? (previewData ?? null) : null;
  const previewErrorOutcome =
    previewRequestToken && previewFailed
      ? requestErrorOutcome(previewError, "Could not load preview.")
      : null;
  const displayedResolved = resolved ?? previewResponse;
  const displayedOutcome = outcome ?? previewErrorOutcome;
  const displayedResolvedToken =
    resolvedToken || (previewResponse ? previewRequestToken : "");

  function confirmCheckIn() {
    if (
      !displayedResolved ||
      tokenRef.current !== displayedResolvedToken ||
      !displayedResolved.can_check_in
    ) {
      return;
    }
    const requestGeneration = previewGenerationRef.current;
    const submittedToken = displayedResolvedToken;
    checkIn.mutate(
      { token: submittedToken, centre_id: displayedResolved.centre_id },
      {
        onSuccess: (record) => {
          if (
            previewGenerationRef.current !== requestGeneration ||
            tokenRef.current !== submittedToken
          ) {
            return;
          }
          setOutcome({ kind: "success", action: "checkin", record });
        },
        onError: (requestError) => {
          if (
            previewGenerationRef.current !== requestGeneration ||
            tokenRef.current !== submittedToken
          ) {
            return;
          }
          setOutcome(
            requestErrorOutcome(requestError, "Could not record check-in."),
          );
        },
      },
    );
  }

  function confirmCheckOut() {
    if (!displayedResolved || tokenRef.current !== displayedResolvedToken) {
      return;
    }
    const requestGeneration = previewGenerationRef.current;
    const submittedToken = displayedResolvedToken;
    checkOut.mutate(
      { token: submittedToken, centre_id: displayedResolved.centre_id },
      {
        onSuccess: (record) => {
          if (
            previewGenerationRef.current !== requestGeneration ||
            tokenRef.current !== submittedToken
          ) {
            return;
          }
          setOutcome({ kind: "success", action: "checkout", record });
        },
        onError: (requestError) => {
          if (
            previewGenerationRef.current !== requestGeneration ||
            tokenRef.current !== submittedToken
          ) {
            return;
          }
          setOutcome(
            requestErrorOutcome(requestError, "Could not record check-out."),
          );
        },
      },
    );
  }

  function cancel() {
    if (!displayedResolved || checkIn.isPending || checkOut.isPending) return;
    setOutcome({
      kind: "cancelled",
      action:
        displayedResolved.attendance_status === "CHECKED_IN"
          ? "checkout"
          : "checkin",
    });
  }

  return (
    <main
      aria-label="QR check-in workflow"
      style={{
        width: "100%",
        maxWidth: 480,
        height: "100%",
        minHeight: 0,
        margin: "0 auto",
        display: "flex",
        flexDirection: "column",
        overflowWrap: "anywhere",
      }}
    >
      <section
        aria-label="QR check-in"
        style={{
          display: "flex",
          flex: 1,
          minHeight: 0,
          flexDirection: "column",
          overflowWrap: "anywhere",
        }}
      >
        {displayedOutcome ? (
          <OutcomeCard
            outcome={displayedOutcome}
            preview={displayedResolved}
            onRetry={
              displayedOutcome.kind === "error" && displayedOutcome.retryable
                ? () => resolveToken()
                : undefined
            }
            kioskMode={kioskMode}
          />
        ) : displayedResolved ? (
          <PreviewCard
            preview={displayedResolved}
            onCheckIn={confirmCheckIn}
            onCheckOut={confirmCheckOut}
            onCancel={cancel}
            pending={checkIn.isPending || checkOut.isPending}
            kioskMode={kioskMode}
          />
        ) : previewPending && previewRequestToken ? (
          <div role="status" style={{ paddingTop: 10 }}>
            Loading preview…
          </div>
        ) : (
          <EmptyState kioskMode={kioskMode} />
        )}
      </section>
    </main>
  );
}

function PreviewCard({
  preview,
  onCheckIn,
  onCheckOut,
  onCancel,
  pending,
  kioskMode,
}: {
  preview: QrCheckInPreviewResponse;
  onCheckIn: () => void;
  onCheckOut: () => void;
  onCancel: () => void;
  pending: boolean;
  kioskMode?: boolean;
}) {
  const checkedIn = preview.attendance_status === "CHECKED_IN";
  // Check-out is never blocked, so a sevadar who is already in never sees the
  // no-active-seva refusal ("Check-in not recorded") on the check-out screen.
  const gates = checkedIn
    ? preview.gates.filter((gate) => gate.code !== ACTIVE_SEVA_GATE)
    : preview.gates;
  const refusal = refusalFor(preview, gates.filter(isBlocking), checkedIn);
  const refused = refusal !== null;
  // A refusal already names every blocking rule, so the list keeps the rest.
  const listedGates = gates.filter(
    (gate) => gate.status !== "INFO" && !(refused && isBlocking(gate)),
  );

  return (
    <div
      className="qr-check-in-surface qr-check-in-preview"
      style={{
        display: "flex",
        flex: 1,
        minHeight: 0,
        flexDirection: "column",
      }}
    >
      {refusal ? (
        <RefusalAlert refusal={refusal} />
      ) : (
        <PreviewStatus
          checkedIn={checkedIn}
          startedAt={preview.attendance_started_at}
        />
      )}

      <PreviewDetails preview={preview} listedGates={listedGates} />

      <PreviewActions
        refused={refused}
        checkedIn={checkedIn}
        pending={pending}
        onConfirm={checkedIn ? onCheckOut : onCheckIn}
        onCancel={onCancel}
        kioskMode={kioskMode}
      />
    </div>
  );
}

function PreviewDetails({
  preview,
  listedGates,
}: {
  preview: QrCheckInPreviewResponse;
  listedGates: CheckInGateRead[];
}) {
  return (
    <QrDetailsRegion
      style={{
        display: "flex",
        flex: 1,
        minHeight: 0,
        flexDirection: "column",
        paddingTop: 12,
      }}
    >
      <PersonDetails preview={preview} />

      {listedGates.length > 0 && (
        <ul style={{ listStyle: "none", padding: 0, margin: "14px 0 0" }}>
          {listedGates.map((gate) => (
            <GateRow key={gate.code} gate={gate} />
          ))}
        </ul>
      )}

      {preview.pool_seva != null && (
        <p
          className="qr-check-in-pool-seva"
          style={{ fontSize: 16, margin: "12px 0 0" }}
        >
          Pool seva: <strong>{preview.pool_seva}</strong>
        </p>
      )}
    </QrDetailsRegion>
  );
}

function PreviewStatus({
  checkedIn,
  startedAt,
}: {
  checkedIn: boolean;
  startedAt: QrCheckInPreviewResponse["attendance_started_at"];
}) {
  return (
    <div className="qr-check-in-status" role="status" style={{ flexShrink: 0 }}>
      <h1
        className="qr-check-in-heading"
        style={{ margin: 0, lineHeight: 1.1 }}
      >
        {checkedIn ? "Attendance check out" : "Attendance check in"}
      </h1>
      {checkedIn && (
        <p
          className="qr-check-in-status-detail faint"
          style={{ margin: "10px 0 0" }}
        >
          Checked in at {formatRecordedAt(startedAt)}
        </p>
      )}
    </div>
  );
}

function PreviewActions({
  refused,
  checkedIn,
  pending,
  onConfirm,
  onCancel,
  kioskMode,
}: {
  refused: boolean;
  checkedIn: boolean;
  pending: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  kioskMode?: boolean;
}) {
  if (refused) {
    return (
      <div style={{ flexShrink: 0, marginTop: 8, textAlign: "center" }}>
        <BackToSims kioskMode={kioskMode} />
      </div>
    );
  }
  return (
    <div className="qr-check-in-actions">
      <button
        className="btn btn-primary qr-check-in-action"
        type="button"
        onClick={onConfirm}
        disabled={pending}
      >
        {pending
          ? checkedIn
            ? "Checking out…"
            : "Checking in…"
          : checkedIn
            ? "Check out"
            : "Check in"}
      </button>
      <button
        className="btn btn-ghost qr-check-in-cancel"
        type="button"
        onClick={onCancel}
        disabled={pending}
      >
        Cancel
      </button>
    </div>
  );
}

function PersonDetails({ preview }: { preview: QrCheckInPreviewResponse }) {
  return (
    <div className="qr-check-in-person">
      {preview.person.photo_url ? (
        <div className="qr-check-in-person-photo">
          <div className="qr-check-in-person-photo-window">
            <Image
              className="qr-check-in-person-photo-image"
              src={fileUrl(preview.person.photo_url) ?? ""}
              alt="Sevadar photo"
              fill
              sizes="(max-width: 480px) 100vw, 400px"
              unoptimized
            />
          </div>
        </div>
      ) : (
        <div
          className="qr-check-in-person-photo"
          role="img"
          aria-label="Sevadar photo"
        >
          <div className="qr-check-in-person-photo-window qr-check-in-person-photo-placeholder">
            {preview.person.display_name.slice(0, 1).toUpperCase()}
          </div>
        </div>
      )}
      <strong className="qr-check-in-person-name">
        {preview.person.display_name}
      </strong>
    </div>
  );
}

function OutcomeCard({
  outcome,
  preview,
  onRetry,
  kioskMode,
}: {
  outcome: Outcome;
  preview: QrCheckInPreviewResponse | null;
  onRetry?: () => void;
  kioskMode?: boolean;
}) {
  const { title, message } = outcomeText(outcome);

  return (
    <div
      className="qr-check-in-surface qr-check-in-outcome"
      style={{
        display: "flex",
        flex: 1,
        minHeight: 0,
        flexDirection: "column",
      }}
    >
      <OutcomeStatus outcome={outcome} title={title} message={message} />
      {preview && (
        <QrDetailsRegion style={{ flex: 1, minHeight: 0, paddingTop: 12 }}>
          <PersonDetails preview={preview} />
        </QrDetailsRegion>
      )}
      <div className="qr-check-in-outcome-footer">
        {onRetry && (
          <div className="qr-check-in-outcome-actions">
            <button
              className="btn btn-primary qr-check-in-action"
              type="button"
              onClick={onRetry}
            >
              Retry
            </button>
          </div>
        )}
        <div className="qr-check-in-outcome-navigation">
          <BackToSims className="qr-check-in-back-link" kioskMode={kioskMode} />
        </div>
      </div>
    </div>
  );
}

function outcomeText(outcome: Outcome): { title: string; message: string } {
  const title =
    outcome.kind === "success"
      ? "Attendance recorded"
      : outcome.kind === "cancelled"
        ? "Attendance not recorded"
        : outcome.notFound || outcome.refused
          ? "Attendance not recorded"
          : "Attendance Error";
  const message =
    outcome.kind === "success"
      ? `Checked ${outcome.action === "checkin" ? "in" : "out"}`
      : outcome.kind === "cancelled"
        ? `Check ${outcome.action === "checkin" ? "in" : "out"} cancelled`
        : outcome.message;
  return { title, message };
}

function OutcomeStatus({
  outcome,
  title,
  message,
}: {
  outcome: Outcome;
  title: string;
  message: string;
}) {
  if (outcome.kind === "error" && outcome.refused) {
    return <RefusalAlert refusal={serverRefusal(title, message)} />;
  }
  if (outcome.kind === "error") {
    return (
      <div
        className="qr-check-in-status"
        style={{ flexShrink: 0, padding: "10px 0 0" }}
      >
        <h1 className="qr-check-in-heading" style={{ margin: 0 }}>
          {title}
        </h1>
        <InlineFeedback variant="error" description={message} />
        {!outcome.fromServer && (
          <p
            className="qr-check-in-status-detail"
            style={{ margin: "12px 0 0" }}
          >
            Please check with office
          </p>
        )}
      </div>
    );
  }
  return (
    <div
      className="qr-check-in-status"
      role="status"
      style={{
        flexShrink: 0,
        padding: "10px 0 0",
        color:
          outcome.kind === "success" ? "var(--ok)" : "var(--gold-tint-ink)",
      }}
    >
      <h1 className="qr-check-in-heading" style={{ margin: 0 }}>
        {title}
      </h1>
      <p
        className="qr-check-in-status-detail"
        style={{ margin: "10px 0 0", whiteSpace: "pre-line" }}
      >
        {message}
      </p>
    </div>
  );
}
