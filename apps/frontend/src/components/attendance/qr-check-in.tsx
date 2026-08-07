"use client";

import * as React from "react";
import axios from "axios";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { useQrCheckIn, useResolveQrCredential } from "@/lib/attendance-api";
import { useSevadar } from "@/lib/people-api";
import { extractQrToken } from "@/lib/qr-checkin";
import type {
  AttendanceRecord,
  QrCredentialResolveResponse,
} from "@/lib/api-types";
import { displayReference } from "@/lib/id-display";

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
    return typeof detail === "string" ? detail : fallback;
  }
  return fallback;
}

function sevadarName(
  sevadar:
    | {
        first_name?: string | null;
        middle_name?: string | null;
        last_name?: string | null;
        human_ref?: string | null;
        legacy_sevadar_id?: number | null;
      }
    | undefined,
): string {
  const name = [sevadar?.first_name, sevadar?.middle_name, sevadar?.last_name]
    .filter(Boolean)
    .join(" ");
  return (
    name ||
    `Sevadar ${displayReference(
      sevadar?.human_ref,
      sevadar?.legacy_sevadar_id,
    )}`
  );
}

function formatRecordedAt(value: string, timeZone?: string | null): string {
  return new Intl.DateTimeFormat(undefined, {
    hour: "numeric",
    minute: "2-digit",
    timeZone: timeZone ?? undefined,
  }).format(new Date(value));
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
    if (!window.BarcodeDetector) {
      setError(
        "Camera scanning is not available in this browser. Use token entry below.",
      );
      startingRef.current = false;
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      setError("Camera access is not available. Use token entry below.");
      startingRef.current = false;
      return;
    }
    const Detector = window.BarcodeDetector;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" } },
        audio: false,
      });
      if (!mountedRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      streamRef.current = stream;
      activeRef.current = true;
      setScanning(true);
      if (!videoRef.current) {
        stopScanner();
        return;
      }
      videoRef.current.srcObject = stream;
      await videoRef.current.play();
      const detector = new Detector({ formats: ["qr_code"] });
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
          if (!activeRef.current || !mountedRef.current) return;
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
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      startingRef.current = false;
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
              Camera scan works on supported HTTPS devices.
            </p>
          </div>
        )}
      </div>
      <div className="row" style={{ gap: 8, marginTop: 10 }}>
        <button
          className="btn btn-soft"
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

export function QrCheckIn() {
  const { centreId, centre } = useCentre();
  const [token, setToken] = React.useState("");
  const [resolved, setResolved] =
    React.useState<QrCredentialResolveResponse | null>(null);
  const [resolvedToken, setResolvedToken] = React.useState("");
  const [checkedIn, setCheckedIn] = React.useState<AttendanceRecord | null>(
    null,
  );
  const [checkedInName, setCheckedInName] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const centreIdRef = React.useRef(centreId);
  const resolveGenerationRef = React.useRef(0);
  const resolveQr = useResolveQrCredential();
  const checkIn = useQrCheckIn();
  const sevadar = useSevadar(resolved?.sevadar_id);

  function resolveToken(rawValue = token) {
    const nextToken = extractQrToken(rawValue);
    if (!centreId || !nextToken) {
      setError("Enter or scan a QR token first.");
      return;
    }
    setToken(nextToken);
    setResolved(null);
    setResolvedToken("");
    setCheckedIn(null);
    setCheckedInName(null);
    setError(null);
    const requestCentreId = centreId;
    const requestGeneration = ++resolveGenerationRef.current;
    resolveQr.mutate(
      { token: nextToken, centre_id: requestCentreId },
      {
        onSuccess: (result) => {
          if (
            centreIdRef.current !== requestCentreId ||
            resolveGenerationRef.current !== requestGeneration
          ) {
            return;
          }
          setResolved(result);
          setResolvedToken(nextToken);
        },
        onError: (requestError) =>
          centreIdRef.current === requestCentreId &&
          resolveGenerationRef.current === requestGeneration &&
          setError(
            apiDetail(
              requestError,
              "QR credential not found at selected centre.",
            ),
          ),
      },
    );
  }

  function confirmCheckIn() {
    if (!centreId || !resolved || token !== resolvedToken) return;
    const requestCentreId = centreId;
    const requestGeneration = resolveGenerationRef.current;
    checkIn.mutate(
      { token: resolvedToken, centre_id: requestCentreId },
      {
        onSuccess: (record) => {
          if (
            centreIdRef.current !== requestCentreId ||
            resolveGenerationRef.current !== requestGeneration
          ) {
            return;
          }
          setCheckedIn(record);
          setCheckedInName(sevadarName(sevadar.data));
          setResolved(null);
          setResolvedToken("");
          setToken("");
          setError(null);
        },
        onError: (requestError) =>
          centreIdRef.current === requestCentreId &&
          resolveGenerationRef.current === requestGeneration &&
          setError(apiDetail(requestError, "Could not record QR check-in.")),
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
            Scan, confirm the resolved person, then record attendance.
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
            value={token}
            onChange={(event) => {
              resolveGenerationRef.current += 1;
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
            style={{ marginTop: 10 }}
            onClick={() => resolveToken()}
            disabled={!centreId || !token.trim() || resolveQr.isPending}
          >
            {resolveQr.isPending ? "Resolving…" : "Resolve QR"}
          </button>

          {resolved && (
            <div
              role="status"
              style={{
                marginTop: 14,
                padding: 12,
                borderRadius: 10,
                border: "1px solid var(--line)",
                background: "var(--surface-2)",
              }}
            >
              <div
                className="faint"
                style={{ fontSize: 11, textTransform: "uppercase" }}
              >
                QR credential verified
              </div>
              <strong style={{ display: "block", marginTop: 4 }}>
                {sevadarName(sevadar.data)}
              </strong>
              {sevadar.isPending && (
                <span
                  className="faint"
                  style={{ display: "block", fontSize: 12 }}
                >
                  Loading person details…
                </span>
              )}
              {sevadar.isError && (
                <span
                  role="alert"
                  style={{
                    display: "block",
                    color: "var(--warn)",
                    fontSize: 12,
                  }}
                >
                  Person details could not be loaded. Check-in is blocked.
                </span>
              )}
              <button
                className="btn btn-primary"
                style={{ marginTop: 10 }}
                onClick={confirmCheckIn}
                disabled={
                  checkIn.isPending || sevadar.isPending || sevadar.isError
                }
              >
                {checkIn.isPending ? "Checking in…" : "Confirm check-in"}
              </button>
            </div>
          )}

          {checkedIn && (
            <div
              role="status"
              style={{ marginTop: 14, color: "var(--success, #18794e)" }}
            >
              <strong>{checkedInName} checked in.</strong>
              <div className="faint" style={{ fontSize: 12, marginTop: 3 }}>
                Attendance record saved at{" "}
                {formatRecordedAt(checkedIn.recorded_at, centre?.timezone)}.
              </div>
            </div>
          )}
          {error && (
            <p
              role="alert"
              style={{ color: "var(--warn)", fontSize: 12.5, marginBottom: 0 }}
            >
              {error}
            </p>
          )}
        </div>
      </div>
    </section>
  );
}
