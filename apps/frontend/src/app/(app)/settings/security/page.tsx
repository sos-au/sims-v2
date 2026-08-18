"use client";

/**
 * Settings → Security — enrol / confirm TOTP for privileged step-up.
 */
import * as React from "react";
import { toast } from "sonner";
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
      toast.success("Scan the QR code in your authenticator app");
    } catch (error) {
      const detail = (error as { response?: { data?: { detail?: string } } })
        ?.response?.data?.detail;
      toast.error(detail || "Could not start authenticator enrolment");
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
      toast.success("Authenticator enrolled");
    } catch (error) {
      const detail = (error as { response?: { data?: { detail?: string } } })
        ?.response?.data?.detail;
      toast.error(detail || "Could not confirm authenticator code");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page field-sheet field-sheet-form">
      <div className="page-head" style={{ marginBottom: 18 }}>
        <div>
          <div className="eyebrow">Settings</div>
          <h1 className="title">Security</h1>
          <p className="subtitle">
            Enrol an authenticator for privileged actions (role changes, user
            provisioning, protected exports). Ordinary sign-in stays
            password-only.
          </p>
        </div>
      </div>

      <div className="card card-pad" style={{ maxWidth: 560 }}>
        {status.isLoading && <p className="faint">Loading MFA status…</p>}
        {status.data && (
          <div style={{ marginBottom: 16, fontSize: 14 }}>
            <div>
              Authenticator:{" "}
              <strong>
                {status.data.confirmed
                  ? "enrolled"
                  : status.data.enrolled
                    ? "pending confirmation"
                    : "not enrolled"}
              </strong>
            </div>
            <div className="faint" style={{ marginTop: 4 }}>
              Session assurance: {status.data.assurance_level}
            </div>
          </div>
        )}

        {status.data?.confirmed && !secret && (
          <div style={{ marginBottom: 14 }}>
            <label className="text-sm font-medium" htmlFor="current-code">
              Current authenticator code (required to replace)
            </label>
            <Input
              id="current-code"
              className="mt-1"
              inputMode="numeric"
              value={currentCode}
              onChange={(e) => setCurrentCode(e.target.value)}
              placeholder="6-digit code"
            />
          </div>
        )}

        {!secret && (
          <Button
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
          <div style={{ display: "grid", gap: 12, marginTop: 8 }}>
            <p style={{ fontSize: 14 }}>
              Scan this QR code with your authenticator app. If scanning is not
              available, enter the secret manually.
            </p>
            {otpauthUri ? (
              <div
                style={{
                  width: 200,
                  height: 200,
                  margin: "4px 0",
                  padding: 10,
                  borderRadius: 10,
                  border: "1px solid var(--line)",
                  background: "white",
                }}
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
            <label className="text-sm font-medium" htmlFor="enrol-secret">
              Manual secret
            </label>
            <code
              id="enrol-secret"
              style={{
                display: "block",
                padding: 10,
                borderRadius: 8,
                background: "var(--muted, #f1f5f9)",
                wordBreak: "break-all",
                fontSize: 13,
              }}
            >
              {secret}
            </code>
            <label className="text-sm font-medium" htmlFor="confirm-code">
              Confirmation code
            </label>
            <Input
              id="confirm-code"
              inputMode="numeric"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="6-digit code"
            />
            <Button
              type="button"
              disabled={busy || code.trim().length < 6}
              onClick={() => void confirmEnrol()}
            >
              Confirm enrolment
            </Button>
          </div>
        )}

        {recoveryCodes && (
          <div style={{ marginTop: 18 }}>
            <h2 style={{ fontSize: 15, fontWeight: 700, marginBottom: 8 }}>
              Recovery codes (save now)
            </h2>
            <p className="faint" style={{ fontSize: 13, marginBottom: 8 }}>
              Each code works once. Store them offline — they will not be shown
              again.
            </p>
            <ul style={{ fontFamily: "monospace", fontSize: 13, margin: 0 }}>
              {recoveryCodes.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}
