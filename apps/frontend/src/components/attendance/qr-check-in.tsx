"use client";

import * as React from "react";
import axios from "axios";
import { Icon } from "@/components/icon";
import { useQrCheckIn, usePreviewQrCredential } from "@/lib/attendance-api";
import { fileUrl } from "@/lib/api";
import type {
  AttendanceRecord,
  CheckInGateRead,
  QrCheckInPreviewResponse,
} from "@/lib/api-types";
import { displayReference } from "@/lib/id-display";
import { extractQrToken } from "@/lib/qr-checkin";

type Barcode = { rawValue?: string };
type BarcodeDetectorInstance = {
  detect(source: HTMLVideoElement): Promise<Barcode[]>;
};
type BarcodeDetectorConstructor = new (options?: {
  formats?: string[];
}) => BarcodeDetectorInstance;

declare global {
  interface Window {
    BarcodeDetector?: BarcodeDetectorConstructor;
  }
}

function apiDetail(error: unknown, fallback: string): string {
  if (axios.isAxiosError<{ detail?: unknown }>(error)) {
    const detail = error.response?.data?.detail;
    if (typeof detail === "string") return detail;
    if (detail && typeof detail === "object" && "message" in detail) {
      const message = detail.message;
      if (typeof message === "string") return message;
    }
  }
  return fallback;
}

function formatRecordedAt(value: string, timeZone: string): string {
  return new Intl.DateTimeFormat(undefined, {
    hour: "numeric",
    minute: "2-digit",
    timeZone,
  }).format(new Date(value));
}

function GateRow({ gate }: { gate: CheckInGateRead }) {
  const blocked = gate.status === "BLOCKED";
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
          width: 22,
          height: 22,
          borderRadius: "50%",
          display: "grid",
          placeItems: "center",
          flex: "0 0 auto",
          color: blocked
            ? "var(--danger, #b42318)"
            : passed
              ? "var(--success, #18794e)"
              : "var(--ink-faint)",
          background: blocked
            ? "var(--danger-tint, #fef3f2)"
            : passed
              ? "var(--success-tint, #ecfdf3)"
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

function QrCamera({ onDetected }: { onDetected: (value: string) => void }) {
  const videoRef = React.useRef<HTMLVideoElement>(null);
  const streamRef = React.useRef<MediaStream | null>(null);
  const timerRef = React.useRef<number | null>(null);
  const activeRef = React.useRef(false);
  const startingRef = React.useRef(false);
  const mountedRef = React.useRef(true);
  const [scanning, setScanning] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  function stopScanner() {
    activeRef.current = false;
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    timerRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
    setScanning(false);
  }

  async function startScanner() {
    if (startingRef.current || activeRef.current) return;
    startingRef.current = true;
    setError(null);
    if (!window.BarcodeDetector || !navigator.mediaDevices?.getUserMedia) {
      setError("Camera scanning is not available. Use token entry below.");
      startingRef.current = false;
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" } },
        audio: false,
      });
      if (!mountedRef.current || !videoRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      streamRef.current = stream;
      activeRef.current = true;
      setScanning(true);
      videoRef.current.srcObject = stream;
      await videoRef.current.play();
      const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
      const scan = async () => {
        if (!activeRef.current || !videoRef.current) return;
        try {
          const match = (await detector.detect(videoRef.current))[0]?.rawValue;
          if (!activeRef.current || !mountedRef.current) return;
          if (match) {
            stopScanner();
            onDetected(match);
            return;
          }
        } catch {
          stopScanner();
          setError(
            "Camera could not read this QR code. Use token entry below.",
          );
          return;
        }
        timerRef.current = window.setTimeout(scan, 250);
      };
      void scan();
    } catch {
      stopScanner();
      setError("Camera permission was not granted. Use token entry below.");
    } finally {
      startingRef.current = false;
    }
  }

  React.useEffect(() => {
    return () => {
      mountedRef.current = false;
      activeRef.current = false;
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
      streamRef.current?.getTracks().forEach((track) => track.stop());
    };
  }, []);

  return (
    <div>
      <div
        style={{
          minHeight: 190,
          borderRadius: 12,
          overflow: "hidden",
          background: "var(--surface-2)",
          border: "1px solid var(--line)",
          display: "grid",
          placeItems: "center",
        }}
      >
        <video
          ref={videoRef}
          muted
          playsInline
          aria-label="QR code camera preview"
          style={{ display: scanning ? "block" : "none", width: "100%" }}
        />
        {!scanning && (
          <div style={{ padding: 24, textAlign: "center" }}>
            <Icon
              name="qr"
              style={{ width: 34, height: 34, color: "var(--indigo)" }}
            />
            <p className="faint" style={{ margin: "10px 0 0", fontSize: 12.5 }}>
              Scan a sevadar card with your phone camera.
            </p>
          </div>
        )}
      </div>
      <div className="row" style={{ gap: 8, marginTop: 10 }}>
        <button
          className="btn btn-soft"
          type="button"
          onClick={scanning ? stopScanner : startScanner}
        >
          <Icon name="qr" /> {scanning ? "Stop camera" : "Start camera"}
        </button>
        {error && (
          <span role="status" style={{ color: "var(--warn)", fontSize: 12 }}>
            {error}
          </span>
        )}
      </div>
    </div>
  );
}

export function QrCheckIn({ initialToken }: { initialToken?: string }) {
  const [token, setToken] = React.useState(() =>
    extractQrToken(initialToken ?? ""),
  );
  const [resolved, setResolved] =
    React.useState<QrCheckInPreviewResponse | null>(null);
  const [resolvedToken, setResolvedToken] = React.useState("");
  const [checkedIn, setCheckedIn] = React.useState<AttendanceRecord | null>(
    null,
  );
  const [checkedInTimezone, setCheckedInTimezone] = React.useState(
    "Australia/Melbourne",
  );
  const [error, setError] = React.useState<string | null>(null);
  const tokenInputRef = React.useRef<HTMLInputElement>(null);
  const preview = usePreviewQrCredential();
  const checkIn = useQrCheckIn();
  const previewGenerationRef = React.useRef(0);
  const initialTokenHandled = React.useRef<string | null>(null);

  function resolveToken(rawValue = token) {
    const nextToken = extractQrToken(rawValue);
    if (!nextToken) {
      setError("Enter or scan a QR token first.");
      return;
    }
    setToken(nextToken);
    window.history.replaceState(null, "", "/check-in");
    setResolved(null);
    setResolvedToken("");
    setCheckedIn(null);
    const requestGeneration = ++previewGenerationRef.current;
    preview.mutate(
      { token: nextToken },
      {
        onSuccess: (result) => {
          if (previewGenerationRef.current !== requestGeneration) return;
          setResolved(result);
          setResolvedToken(nextToken);
        },
        onError: (requestError) =>
          previewGenerationRef.current === requestGeneration &&
          setError(apiDetail(requestError, "QR credential not found.")),
      },
    );
  }

  React.useEffect(() => {
    if (!initialToken || initialTokenHandled.current === initialToken) return;
    initialTokenHandled.current = initialToken;
    const nextToken = extractQrToken(initialToken);
    if (!nextToken) return;
    window.history.replaceState(null, "", "/check-in");
    const requestGeneration = ++previewGenerationRef.current;
    preview.mutate(
      { token: nextToken },
      {
        onSuccess: (result) => {
          if (previewGenerationRef.current !== requestGeneration) return;
          setToken(nextToken);
          setResolved(result);
          setResolvedToken(nextToken);
        },
        onError: (requestError) =>
          previewGenerationRef.current === requestGeneration &&
          setError(apiDetail(requestError, "QR credential not found.")),
      },
    );
  }, [initialToken, preview]);


  function confirmCheckIn() {
    if (!resolved || token !== resolvedToken || !resolved.can_check_in) return;
    checkIn.mutate(
      { token: resolvedToken, centre_id: resolved.centre_id },
      {
        onSuccess: (record) => {
          setCheckedIn(record);
          setCheckedInTimezone(resolved.centre_timezone);
          setResolved(null);
          setResolvedToken("");
          setToken("");
          setError(null);
        },
        onError: (requestError) =>
          setError(apiDetail(requestError, "Could not record check-in.")),
      },
    );
  }

  return (
    <section className="card card-pad" style={{ marginBottom: 18 }}>
      <div className="row" style={{ gap: 10, marginBottom: 14 }}>
        <Icon name="qr" style={{ color: "var(--indigo)" }} />
        <div>
          <h2 className="sec" style={{ margin: 0 }}>
            QR check-in
          </h2>
          <p className="faint" style={{ margin: "4px 0 0", fontSize: 12.5 }}>
            Scan, review identity and gates, then record attendance.
          </p>
        </div>
      </div>

      <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
        <div style={{ flex: "1 1 320px", minWidth: 0 }}>
          <QrCamera onDetected={resolveToken} />
        </div>
        <div style={{ flex: "1 1 320px", minWidth: 0 }}>
          <label
            htmlFor="qr-token"
            className="faint"
            style={{ display: "block", fontSize: 12 }}
          >
            QR token or card URL
          </label>
          <input
            id="qr-token"
            ref={tokenInputRef}
            value={token}
            onChange={(event) => {
              previewGenerationRef.current += 1;
              setToken(event.target.value);
              setResolved(null);
              setResolvedToken("");
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter") resolveToken();
            }}
            autoComplete="off"
            spellCheck={false}
            placeholder="Paste token or card URL"
            style={{ width: "100%", marginTop: 6 }}
          />
          <button
            className="btn btn-primary"
            type="button"
            style={{ marginTop: 10 }}
            onClick={() => resolveToken()}
            disabled={!token.trim() || preview.isPending}
          >
            {preview.isPending ? "Loading preview…" : "Review check-in"}
          </button>

          {resolved && (
            <PreviewCard
              preview={resolved}
              onConfirm={confirmCheckIn}
              pending={checkIn.isPending}
            />
          )}
          {checkedIn && (
            <div
              role="status"
              style={{ marginTop: 14, color: "var(--success, #18794e)" }}
            >
              <strong>Attendance recorded.</strong>
              <div className="faint" style={{ fontSize: 12, marginTop: 3 }}>
                Saved at{" "}
                {formatRecordedAt(checkedIn.recorded_at, checkedInTimezone)}.
              </div>
              <button
                className="btn btn-ghost btn-sm"
                type="button"
                style={{ marginTop: 10 }}
                onClick={() => {
                  setCheckedIn(null);
                  tokenInputRef.current?.focus();
                }}
              >
                Scan next
              </button>
            </div>
          )}
          {error && (
            <p role="alert" style={{ color: "var(--warn)", fontSize: 12.5 }}>
              {error}
            </p>
          )}
        </div>
      </div>
    </section>
  );
}

function PreviewCard({
  preview,
  onConfirm,
  pending,
}: {
  preview: QrCheckInPreviewResponse;
  onConfirm: () => void;
  pending: boolean;
}) {
  const reference = displayReference(
    preview.person.human_ref,
    preview.person.simsv1_sevadar_id,
  );
  return (
    <div
      role="status"
      style={{
        marginTop: 14,
        padding: 14,
        borderRadius: 12,
        border: "1px solid var(--line)",
        background: "var(--surface-2)",
      }}
    >
      <div className="row" style={{ gap: 12, alignItems: "center" }}>
        {preview.person.photo_url ? (
          <div
            role="img"
            aria-label="Sevadar photo"
            style={{
              width: 48,
              height: 48,
              borderRadius: "50%",
              backgroundImage: `url(${fileUrl(preview.person.photo_url)})`,
              backgroundPosition: "center",
              backgroundSize: "cover",
              flex: "0 0 auto",
            }}
          />
        ) : (
          <div
            style={{
              width: 48,
              height: 48,
              borderRadius: "50%",
              display: "grid",
              placeItems: "center",
              background: "var(--indigo-tint2)",
              color: "var(--indigo)",
              fontWeight: 800,
            }}
          >
            {preview.person.display_name.slice(0, 1).toUpperCase()}
          </div>
        )}
        <div>
          <strong style={{ display: "block" }}>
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
      <ul style={{ listStyle: "none", padding: 0, margin: "14px 0 0" }}>
        {preview.gates.map((gate) => (
          <GateRow key={gate.code} gate={gate} />
        ))}
      </ul>
      {preview.pool_seva && (
        <p className="faint" style={{ fontSize: 12, margin: "10px 0 0" }}>
          Pool seva: <strong>Active · {preview.pool_seva}</strong>
        </p>
      )}
      {!preview.pool_seva && (
        <p className="faint" style={{ fontSize: 12, margin: "10px 0 0" }}>
          Pool seva: <strong>None</strong>
        </p>
      )}
      {!preview.can_check_in && (
        <p
          role="alert"
          style={{
            color: "var(--danger, #b42318)",
            fontSize: 12.5,
            margin: "10px 0 0",
          }}
        >
          Check-in cannot be completed. Please see the admin office.
        </p>
      )}
      {preview.attendance_status === "CHECKED_IN" && (
        <p style={{ color: "var(--warn)", fontSize: 12, margin: "10px 0 0" }}>
          Already checked in today. Check out before starting another session.
        </p>
      )}
      <button
        className="btn btn-primary"
        type="button"
        style={{ marginTop: 12, width: "100%" }}
        onClick={onConfirm}
        disabled={
          pending ||
          !preview.can_check_in ||
          preview.attendance_status === "CHECKED_IN"
        }
      >
        {pending
          ? "Checking in…"
          : preview.can_check_in
            ? "Confirm check-in"
            : "Check-in blocked"}
      </button>
    </div>
  );
}
