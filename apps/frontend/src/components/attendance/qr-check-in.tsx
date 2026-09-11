"use client";

import * as React from "react";
import Link from "next/link";
import axios from "axios";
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
import { formatDisplayTime } from "@/lib/utils";

function apiDetail(error: unknown, fallback: string): string {
  if (axios.isAxiosError<{ detail?: unknown }>(error)) {
    const detail = error.response?.data?.detail;
    if (typeof detail === "string") return detail;
    if (detail && typeof detail === "object" && "message" in detail) {
      const message = detail.message;
      if (typeof message === "string") return message;
    }
  }
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

function apiStatus(error: unknown): number | undefined {
  return axios.isAxiosError(error) ? error.response?.status : undefined;
}

function formatRecordedAt(value: string | null | undefined, timeZone: string) {
  return value ? (formatDisplayTime(value, timeZone) ?? value) : "Unknown";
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
  | { kind: "error"; message: string; retryable: boolean; notFound?: boolean };

function requestErrorOutcome(error: unknown, fallback: string): Outcome {
  const notFound = apiStatus(error) === 404;
  return {
    kind: "error",
    message: notFound ? "Sevadar not found" : apiDetail(error, fallback),
    retryable: !notFound,
    notFound,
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

function BackToSims({ className }: { className?: string } = {}) {
  return (
    <Link className={className} href="/" style={backLinkStyle}>
      Back to SIMS
    </Link>
  );
}

function EmptyState() {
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
      <BackToSims />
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
  const regionRef = React.useRef<HTMLDivElement>(null);
  const [isOverflowing, setIsOverflowing] = React.useState(false);

  React.useEffect(() => {
    const region = regionRef.current;
    if (!region) return;

    const updateOverflow = () => {
      setIsOverflowing(region.scrollHeight > region.clientHeight);
    };
    updateOverflow();
    if (typeof ResizeObserver === "undefined") return;

    const observer = new ResizeObserver(updateOverflow);
    observer.observe(region);
    const content = region.firstElementChild;
    if (content) observer.observe(content);
    return () => observer.disconnect();
  }, [children]);

  return (
    <div
      ref={regionRef}
      className="qr-check-in-scroll"
      role={isOverflowing ? "region" : undefined}
      aria-label={isOverflowing ? "Sevadar details" : undefined}
      tabIndex={isOverflowing ? 0 : undefined}
      style={{
        ...style,
        overflowY: isOverflowing ? "auto" : "visible",
      }}
    >
      {children}
    </div>
  );
}

export function QrCheckIn({ initialToken }: { initialToken?: string }) {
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
          />
        ) : displayedResolved ? (
          <PreviewCard
            preview={displayedResolved}
            onCheckIn={confirmCheckIn}
            onCheckOut={confirmCheckOut}
            onCancel={cancel}
            pending={checkIn.isPending || checkOut.isPending}
          />
        ) : previewPending && previewRequestToken ? (
          <div role="status" style={{ paddingTop: 10 }}>
            Loading preview…
          </div>
        ) : (
          <EmptyState />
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
}: {
  preview: QrCheckInPreviewResponse;
  onCheckIn: () => void;
  onCheckOut: () => void;
  onCancel: () => void;
  pending: boolean;
}) {
  const blockedGate = preview.gates.find(
    (gate) => gate.status === "BLOCKED" || gate.blocks_check_in,
  );
  const hardBlocked = preview.person_status === "Blocked";
  const inactive = preview.person_status !== "Active";
  const checkedIn = preview.attendance_status === "CHECKED_IN";
  const gateRefusesCheckIn = Boolean(blockedGate) && !checkedIn;
  const refused = hardBlocked || inactive || gateRefusesCheckIn;
  const heading = hardBlocked
    ? "ENTRY NOT ALLOWED"
    : refused
      ? "Attendance not recorded"
      : checkedIn
        ? "Attendance check out"
        : "Attendance check in";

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
      <div
        className="qr-check-in-status"
        role="status"
        style={{ flexShrink: 0 }}
      >
        <h1
          className="qr-check-in-heading"
          style={{
            margin: 0,
            color: hardBlocked ? "var(--danger)" : undefined,
            fontSize: hardBlocked ? 26 : undefined,
            lineHeight: 1.1,
          }}
        >
          {heading}
        </h1>
        {hardBlocked ? (
          <p
            style={{
              margin: "10px 0 0",
              fontWeight: 800,
              color: "var(--danger)",
            }}
          >
            DO NOT ENTER
            <br />
            <span style={{ fontWeight: 600 }}>Please Turn Back</span>
          </p>
        ) : inactive ? (
          <p style={{ margin: "10px 0 0", color: "var(--warn)" }}>
            <strong>Sevadar not Active!</strong>
            <br />
            Please check with office
          </p>
        ) : blockedGate ? (
          <p style={{ margin: "10px 0 0", color: "var(--danger)" }}>
            <strong>{blockedGate.label}</strong>
            <br />
            {blockedGate.detail}
            <br />
            Please check with office
          </p>
        ) : null}
        {!refused && checkedIn && (
          <p
            className="qr-check-in-status-detail faint"
            style={{ margin: "10px 0 0" }}
          >
            Checked in at{" "}
            {formatRecordedAt(
              preview.attendance_started_at,
              preview.centre_timezone,
            )}
          </p>
        )}
      </div>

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

        {preview.gates.some((gate) => gate.status !== "INFO") && (
          <ul style={{ listStyle: "none", padding: 0, margin: "14px 0 0" }}>
            {preview.gates
              .filter((gate) => gate.status !== "INFO")
              .map((gate) => (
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

      {!refused ? (
        <div className="qr-check-in-actions">
          <button
            className="btn btn-primary qr-check-in-action"
            type="button"
            onClick={checkedIn ? onCheckOut : onCheckIn}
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
      ) : (
        <div style={{ flexShrink: 0, marginTop: 8, textAlign: "center" }}>
          <BackToSims />
        </div>
      )}
    </div>
  );
}

function PersonDetails({ preview }: { preview: QrCheckInPreviewResponse }) {
  return (
    <div className="qr-check-in-person">
      {preview.person.photo_url ? (
        <div
          role="img"
          aria-label="Sevadar photo"
          style={{
            width: "100%",
            aspectRatio: "4 / 3",
            borderRadius: 12,
            backgroundImage: `url(${fileUrl(preview.person.photo_url)})`,
            backgroundPosition: "center",
            backgroundSize: "cover",
          }}
        />
      ) : (
        <div
          role="img"
          aria-label="Sevadar photo"
          style={{
            width: "100%",
            aspectRatio: "4 / 3",
            borderRadius: 12,
            display: "grid",
            placeItems: "center",
            background: "var(--indigo-tint2)",
            color: "var(--indigo)",
            fontSize: 64,
            fontWeight: 800,
          }}
        >
          {preview.person.display_name.slice(0, 1).toUpperCase()}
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
}: {
  outcome: Outcome;
  preview: QrCheckInPreviewResponse | null;
  onRetry?: () => void;
}) {
  const title =
    outcome.kind === "success"
      ? "Attendance recorded"
      : outcome.kind === "cancelled"
        ? "Attendance not recorded"
        : outcome.notFound
          ? "Attendance not recorded"
          : "Attendance Error";
  const message =
    outcome.kind === "success"
      ? `Checked ${outcome.action === "checkin" ? "in" : "out"}`
      : outcome.kind === "cancelled"
        ? `Check ${outcome.action === "checkin" ? "in" : "out"} cancelled`
        : outcome.message;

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
      <div
        className="qr-check-in-status"
        role="alert"
        style={{
          flexShrink: 0,
          padding: "10px 0 0",
          color:
            outcome.kind === "success"
              ? "var(--ok)"
              : outcome.kind === "error"
                ? "var(--danger)"
                : "var(--gold-tint-ink)",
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
        {outcome.kind === "error" && (
          <p
            className="qr-check-in-status-detail"
            style={{ margin: "6px 0 0" }}
          >
            Please check with office
          </p>
        )}
      </div>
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
          <BackToSims className="qr-check-in-back-link" />
        </div>
      </div>
    </div>
  );
}
