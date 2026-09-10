"use client";

import * as React from "react";
import axios from "axios";
import { Icon } from "@/components/icon";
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
import { displayReference } from "@/lib/id-display";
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
    retryable: true,
    notFound,
  };
}

export function QrCheckIn({ initialToken }: { initialToken?: string }) {
  const [token, setToken] = React.useState(() =>
    extractQrToken(initialToken ?? ""),
  );
  const [resolved, setResolved] =
    React.useState<QrCheckInPreviewResponse | null>(null);
  const [resolvedToken, setResolvedToken] = React.useState("");
  const [outcome, setOutcome] = React.useState<Outcome | null>(null);
  const [previewRequestToken, setPreviewRequestToken] = React.useState("");
  const tokenInputRef = React.useRef<HTMLInputElement>(null);
  const preview = usePreviewQrCredential();
  const checkIn = useQrCheckIn();
  const checkOut = useQrCheckOut();
  const previewGenerationRef = React.useRef(0);
  const initialTokenHandled = React.useRef<string | null>(null);
  const tokenRef = React.useRef(token);

  const resolveToken = React.useCallback(
    (rawValue?: string) => {
      const nextToken = extractQrToken(rawValue ?? token);
      if (!nextToken) {
        setOutcome({
          kind: "error",
          message: "Enter or scan a QR token first.",
          retryable: false,
        });
        return;
      }
      tokenRef.current = nextToken;
      setToken(nextToken);
      setResolved(null);
      setResolvedToken("");
      setOutcome(null);
      setPreviewRequestToken(nextToken);
      const requestGeneration = ++previewGenerationRef.current;
      preview.mutate(
        { token: nextToken },
        {
          onSuccess: (result) => {
            if (previewGenerationRef.current !== requestGeneration) return;
            setResolved(result);
            setResolvedToken(nextToken);
          },
          onError: (requestError) => {
            if (previewGenerationRef.current !== requestGeneration) return;
            setOutcome(
              requestErrorOutcome(requestError, "Could not load preview."),
            );
          },
        },
      );
    },
    [preview, token],
  );

  const initialTokenValue = React.useMemo(
    () => extractQrToken(initialToken ?? ""),
    [initialToken],
  );

  React.useEffect(() => {
    if (
      !initialTokenValue ||
      initialTokenHandled.current === initialTokenValue
    ) {
      return;
    }
    const timer = window.setTimeout(() => {
      initialTokenHandled.current = initialTokenValue;
      resolveToken(initialTokenValue);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [initialTokenValue, resolveToken]);
  const previewResponse =
    previewRequestToken && preview.isSuccess ? (preview.data ?? null) : null;
  const previewErrorOutcome =
    previewRequestToken && preview.isError
      ? requestErrorOutcome(preview.error, "Could not load preview.")
      : null;
  const displayedResolved = resolved ?? previewResponse;
  const displayedOutcome = outcome ?? previewErrorOutcome;
  const displayedResolvedToken =
    resolvedToken || (previewResponse ? previewRequestToken : "");

  function resetForNext() {
    setPreviewRequestToken("");
    ++previewGenerationRef.current;
    setResolved(null);
    setResolvedToken("");
    setOutcome(null);
    tokenRef.current = "";
    setToken("");
    tokenInputRef.current?.focus();
  }

  function confirmCheckIn() {
    if (
      !displayedResolved ||
      token !== displayedResolvedToken ||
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
    if (!displayedResolved || token !== displayedResolvedToken) return;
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
    <section
      className="card card-pad"
      style={{ width: "100%", maxWidth: 480, margin: "0 auto 18px" }}
    >
      <div className="row" style={{ gap: 10, marginBottom: 14 }}>
        <Icon name="qr" style={{ color: "var(--indigo)" }} />
        <div>
          <h2 className="sec" style={{ margin: 0 }}>
            QR check-in
          </h2>
          <p className="faint" style={{ margin: "4px 0 0", fontSize: 12.5 }}>
            Scan a sevadar card or review a card link.
          </p>
        </div>
      </div>

      {preview.isPending && (
        <div role="status" className="empty" style={{ marginBottom: 14 }}>
          Loading preview…
        </div>
      )}

      {displayedOutcome ? (
        <OutcomeCard
          outcome={displayedOutcome}
          preview={displayedResolved}
          onRetry={
            displayedOutcome.kind === "error" && displayedOutcome.retryable
              ? () => resolveToken()
              : undefined
          }
          onNext={resetForNext}
        />
      ) : displayedResolved ? (
        <PreviewCard
          preview={displayedResolved}
          onCheckIn={confirmCheckIn}
          onCheckOut={confirmCheckOut}
          onCancel={cancel}
          pending={checkIn.isPending || checkOut.isPending}
        />
      ) : null}

      <div
        style={{
          marginTop: 18,
          paddingTop: 14,
          borderTop: "1px solid var(--line)",
        }}
      >
        <label
          htmlFor="qr-token"
          className="faint"
          style={{ display: "block", fontSize: 12 }}
        >
          Manual fallback: QR token or card URL
        </label>
        <input
          id="qr-token"
          ref={tokenInputRef}
          value={token}
          onChange={(event) => {
            tokenRef.current = event.target.value;
            setPreviewRequestToken("");
            ++previewGenerationRef.current;
            setToken(event.target.value);
            setResolved(null);
            setResolvedToken("");
            setOutcome(null);
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter") resolveToken();
          }}
          autoComplete="off"
          spellCheck={false}
          placeholder="Paste token or card URL"
          style={{ width: "100%", marginTop: 6, minHeight: 44 }}
        />
        <button
          className="btn btn-soft"
          type="button"
          style={{ marginTop: 10, minHeight: 44, width: "100%" }}
          onClick={() => resolveToken()}
          disabled={!token.trim() || preview.isPending}
        >
          {preview.isPending ? "Loading preview…" : "Review check-in"}
        </button>
      </div>
    </section>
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
  const reference = displayReference(
    preview.person.human_ref,
    preview.person.simsv1_sevadar_id,
  );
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
    <div>
      <div
        role="status"
        style={{
          marginBottom: 14,
          padding: 14,
          borderRadius: 12,
          border: "1px solid var(--line)",
          background: hardBlocked ? "var(--danger-tint)" : "var(--surface-2)",
        }}
      >
        <h1
          style={{
            margin: 0,
            color: hardBlocked ? "var(--danger)" : undefined,
            fontSize: hardBlocked ? 26 : 21,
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
          <p className="faint" style={{ margin: "10px 0 0" }}>
            Checked in at{" "}
            {formatRecordedAt(
              preview.attendance_started_at,
              preview.centre_timezone,
            )}{" "}
            ({preview.centre_timezone})
          </p>
        )}
      </div>

      <PersonDetails preview={preview} reference={reference} />

      {preview.gates.some((gate) => gate.status !== "INFO") && (
        <ul style={{ listStyle: "none", padding: 0, margin: "14px 0 0" }}>
          {preview.gates
            .filter((gate) => gate.status !== "INFO")
            .map((gate) => (
              <GateRow key={gate.code} gate={gate} />
            ))}
        </ul>
      )}

      <p className="faint" style={{ fontSize: 12, margin: "10px 0 0" }}>
        Pool seva: <strong>{preview.pool_seva ?? "None"}</strong>
      </p>

      {!refused && (
        <div className="row" style={{ gap: 8, marginTop: 14 }}>
          <button
            className="btn btn-primary"
            type="button"
            style={{ minHeight: 44, flex: 1 }}
            onClick={checkedIn ? onCheckOut : onCheckIn}
            disabled={pending}
          >
            {pending
              ? checkedIn
                ? "Checking out…"
                : "Checking in…"
              : checkedIn
                ? "Checkout"
                : "Checkin"}
          </button>
          <button
            className="btn btn-ghost"
            type="button"
            style={{ minHeight: 44, flex: 1 }}
            onClick={onCancel}
            disabled={pending}
          >
            Cancel
          </button>
        </div>
      )}
    </div>
  );
}

function PersonDetails({
  preview,
  reference,
}: {
  preview: QrCheckInPreviewResponse;
  reference: string;
}) {
  return (
    <div>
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
      <div style={{ marginTop: 12 }}>
        <strong style={{ display: "block", fontSize: 18 }}>
          {preview.person.display_name}
        </strong>
        <span className="faint" style={{ fontSize: 12 }}>
          {reference} · {preview.credential_kind} card
        </span>
        {preview.person.simsv1_card_id && (
          <span className="faint" style={{ display: "block", fontSize: 12 }}>
            SIMS v1 card ID: {preview.person.simsv1_card_id}
          </span>
        )}
      </div>
    </div>
  );
}

function OutcomeCard({
  outcome,
  preview,
  onRetry,
  onNext,
}: {
  outcome: Outcome;
  preview: QrCheckInPreviewResponse | null;
  onRetry?: () => void;
  onNext: () => void;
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
      ? `✓ checked ${outcome.action === "checkin" ? "in" : "out"}`
      : outcome.kind === "cancelled"
        ? `⚠ ${outcome.action === "checkin" ? "checkin" : "checkout"} cancelled`
        : `⚠ ${outcome.message}`;

  return (
    <div>
      <div
        role="alert"
        style={{
          marginTop: preview ? 14 : 0,
          padding: 14,
          borderRadius: 12,
          background:
            outcome.kind === "success"
              ? "var(--ok-tint)"
              : outcome.kind === "error"
                ? "var(--danger-tint)"
                : "var(--warn-tint)",
          color:
            outcome.kind === "success"
              ? "var(--ok)"
              : outcome.kind === "error"
                ? "var(--danger)"
                : "var(--warn)",
        }}
      >
        <h1 style={{ margin: 0, fontSize: 21 }}>{title}</h1>
        <p style={{ margin: "10px 0 0", whiteSpace: "pre-line" }}>{message}</p>
        {outcome.kind === "error" &&
          outcome.message === "Sevadar not found" && (
            <p style={{ margin: "6px 0 0" }}>Please check with office</p>
          )}
        {outcome.kind === "error" &&
          outcome.message !== "Sevadar not found" && (
            <p style={{ margin: "6px 0 0" }}>Please check with office</p>
          )}
      </div>
      {preview && (
        <PersonDetails
          preview={preview}
          reference={displayReference(
            preview.person.human_ref,
            preview.person.simsv1_sevadar_id,
          )}
        />
      )}
      <div className="row" style={{ gap: 8, marginTop: 14 }}>
        {onRetry && (
          <button
            className="btn btn-primary"
            type="button"
            style={{ minHeight: 44, flex: 1 }}
            onClick={onRetry}
          >
            Retry
          </button>
        )}
        <button
          className="btn btn-ghost"
          type="button"
          style={{ minHeight: 44, flex: 1 }}
          onClick={onNext}
        >
          Scan next
        </button>
      </div>
    </div>
  );
}
