"use client";

import { toast } from "sonner";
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
  verified,
}: {
  sevadarId: string;
  certificateId: string;
  verified: boolean;
}) {
  const verify = useVerifyCertificate(sevadarId);
  const unverify = useUnverifyCertificate(sevadarId);
  const isPending = verify.isPending || unverify.isPending;

  function handleClick() {
    if (verified) {
      unverify.mutate(certificateId, {
        onError: () => toast.error("Could not update verification"),
      });
    } else {
      verify.mutate(certificateId, {
        onSuccess: () => toast.success("Certificate marked as verified"),
        onError: () => toast.error("Could not update verification"),
      });
    }
  }

  return (
    <button
      type="button"
      role="switch"
      aria-checked={verified}
      aria-label={
        verified
          ? "Certificate verified — click to mark as not verified"
          : "Certificate not verified — click to mark as verified"
      }
      className="verify-toggle"
      disabled={isPending}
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
