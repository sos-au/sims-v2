"use client";

/**
 * Settings → Security — enrol / confirm TOTP for privileged step-up.
 */
import { SectionSurface as SimsSectionSurface } from "@/components/ui/material-controls";
import * as React from "react";
import { feedback } from "@/lib/feedback";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { QRCodeCanvas } from "qrcode.react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { beginMfaEnrol, confirmMfaEnrol, fetchMfaStatus } from "@/lib/mfa-api";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

export default function SecuritySettingsPage() {
  const qc = useQueryClient();
  const status = useQuery({
    queryKey: queryKeys.mfaStatus,
    queryFn: fetchMfaStatus,
    staleTime: CACHE_POLICY.operational,
  });

  const [secret, setSecret] = React.useState<string | null>(null);
  const [otpauthUri, setOtpauthUri] = React.useState<string | null>(null);
  const [code, setCode] = React.useState("");
  const [recoveryCodes, setRecoveryCodes] = React.useState<string[] | null>(
    null,
  );
  const [busy, setBusy] = React.useState(false);
  const [currentCode, setCurrentCode] = React.useState("");

  React.useEffect(() => {
    if (!recoveryCodes) return;
    document.getElementById("recovery-codes-heading")?.focus();
  }, [recoveryCodes]);

  async function startEnrol() {
    setBusy(true);
    setRecoveryCodes(null);
    try {
      const body =
        status.data?.confirmed && currentCode.trim()
          ? { current_code: currentCode.trim() }
          : {};
      const began = await beginMfaEnrol(body);
      setSecret(began.secret);
      setOtpauthUri(began.otpauth_uri);
      setCode("");
      feedback.success("Scan the QR code in your authenticator app");
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: "Could not start authenticator enrolment",
        description: "Try again.",
      });
    } finally {
      setBusy(false);
    }
  }

  async function confirmEnrol() {
    setBusy(true);
    try {
      const result = await confirmMfaEnrol({ code: code.trim() });
      setRecoveryCodes(result.recovery_codes);
      setSecret(null);
      setOtpauthUri(null);
      setCode("");
      setCurrentCode("");
      await qc.invalidateQueries({ queryKey: queryKeys.mfaStatus });
      feedback.success("Authenticator enrolled");
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: "Could not confirm authenticator code",
        description: "Check the code and try again.",
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page fade-in field-sheet field-sheet-list settings-detail-page">
      <div className="page-head">
        <div>
          <h1 className="title">Security</h1>
          <p className="subtitle settings-detail-intro">
            Enrol an authenticator for privileged actions (role changes, user
            provisioning, protected exports). Ordinary sign-in stays
            password-only.
          </p>
        </div>
      </div>

      <SimsSectionSurface
        className="settings-detail-card card card-pad"
        aria-label="Authenticator enrolment"
        style={{ maxWidth: 560 }}
      >
        {status.isLoading && (
          <p className="settings-detail-note">Loading MFA status…</p>
        )}
        {status.data && (
          <div className="settings-status-strip">
            <div className="settings-status-item">
              <span className="settings-label">Authenticator</span>
              <strong className="settings-status-value">
                {status.data.confirmed
                  ? "enrolled"
                  : status.data.enrolled
                    ? "pending confirmation"
                    : "not enrolled"}
              </strong>
            </div>
            <div className="settings-status-item">
              <span className="settings-label">Session assurance</span>
              <strong className="settings-status-value">
                {status.data.assurance_level}
              </strong>
            </div>
          </div>
        )}

        {status.data?.confirmed && !secret && (
          <div className="settings-field">
            <label className="settings-field-label" htmlFor="current-code">
              Current authenticator code (required to replace)
            </label>
            <Input
              id="current-code"
              className="settings-input"
              inputMode="numeric"
              value={currentCode}
              onChange={(e) => setCurrentCode(e.target.value)}
              placeholder="6-digit code"
            />
          </div>
        )}

        {!secret && (
          <Button
            className="settings-action"
            type="button"
            disabled={busy || (status.data?.confirmed && !currentCode.trim())}
            onClick={() => void startEnrol()}
          >
            {status.data?.confirmed
              ? "Replace authenticator"
              : "Set up authenticator"}
          </Button>
        )}

        {secret && (
          <div className="settings-enrolment">
            <p className="settings-help">
              Scan this QR code with your authenticator app. If scanning is not
              available, enter the secret manually.
            </p>
            {otpauthUri ? (
              <div
                className="settings-qr"
                aria-label="Authenticator enrolment QR code"
              >
                <QRCodeCanvas
                  value={otpauthUri}
                  size={512}
                  level="M"
                  marginSize={2}
                  style={{ width: 180, height: 180 }}
                />
              </div>
            ) : null}
            <label className="settings-field-label" htmlFor="enrol-secret">
              Manual secret
            </label>
            <code id="enrol-secret" className="settings-secret">
              {secret}
            </code>
            <label className="settings-field-label" htmlFor="confirm-code">
              Confirmation code
            </label>
            <Input
              id="confirm-code"
              className="settings-input"
              autoFocus
              inputMode="numeric"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="6-digit code"
            />
            <Button
              className="settings-action"
              type="button"
              disabled={busy || code.trim().length < 6}
              onClick={() => void confirmEnrol()}
            >
              Confirm enrolment
            </Button>
          </div>
        )}

        {recoveryCodes && (
          <section className="settings-recovery">
            <h2
              id="recovery-codes-heading"
              className="settings-section-title"
              tabIndex={-1}
            >
              Recovery codes (save now)
            </h2>
            <p className="settings-help">
              Each code works once. Store them offline — they will not be shown
              again.
            </p>
            <ul className="settings-recovery-codes">
              {recoveryCodes.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </section>
        )}
      </SimsSectionSurface>
    </div>
  );
}
