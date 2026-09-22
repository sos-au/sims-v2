"use client";

import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import {
  useUnverifyCertificate,
  useVerifyCertificate,
} from "@/lib/certificate-verification-api";

/**
 * Sliding "Not Verified" / "Verified" toggle for a sevadar certificate — a
 * human confirms they have checked the physical/scanned copy against the
 * record. Starts Not Verified (red); clicking moves it to Verified (green).
 * Same red/green language as the "Verified" badge on the profile header.
 */
export function CertificateVerifyToggle({
  sevadarId,
  certificateId,
  certificateName,
  verified,
  canWrite,
}: {
  sevadarId: string;
  certificateId: string;
  certificateName: string;
  verified: boolean;
  canWrite: boolean;
}) {
  const verify = useVerifyCertificate(sevadarId);
  const unverify = useUnverifyCertificate(sevadarId);
  const isPending = verify.isPending || unverify.isPending;
  const actionLabel = canWrite
    ? verified
      ? "verified, click to mark as not verified"
      : "not verified, click to mark as verified"
    : verified
      ? "verified, read only"
      : "not verified, read only";

  function handleClick() {
    if (verified) {
      unverify.mutate(certificateId, {
        onError: () => feedback.error("Could not update verification"),
      });
    } else {
      verify.mutate(certificateId, {
        onSuccess: () => feedback.success("Certificate marked as verified"),
        onError: () => feedback.error("Could not update verification"),
      });
    }
  }

  return (
    <button
      type="button"
      role="switch"
      aria-checked={verified}
      aria-label={`${certificateName}: ${actionLabel}`}
      className="verify-toggle"
      disabled={isPending || !canWrite}
      onClick={handleClick}
    >
      <span className="verify-toggle-label">
        {verified ? "Verified" : "Not Verified"}
      </span>
      <span className="verify-toggle-thumb">
        <Icon name={verified ? "check" : "x"} />
      </span>
    </button>
  );
}
