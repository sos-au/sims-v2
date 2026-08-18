"use client";

import * as React from "react";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { useCertificateTypes } from "@/lib/certificate-types-api";
import {
  useCheckInRules,
  useUpsertCheckInRule,
} from "@/lib/check-in-policy-api";

export default function CheckInSettingsPage() {
  const { centre, centreId } = useCentre();
  const { canInCentre, isLoading: userLoading } = useCurrentUser();
  const canManage = canInCentre("check_in_policy.manage", centreId);
  const { data: rules = [], isLoading: rulesLoading } = useCheckInRules(
    centreId,
    canManage,
  );
  const { data: certificateTypes = [], isLoading: certificatesLoading } =
    useCertificateTypes(centreId);
  const upsert = useUpsertCheckInRule();

  if (userLoading) return null;

  if (!canManage) {
    return (
      <div
        className="card card-pad"
        style={{ maxWidth: 560, margin: "40px auto" }}
      >
        <Icon
          name="settings"
          style={{ width: 28, height: 28, color: "var(--ink-faint)" }}
        />
        <h1 style={{ fontSize: 18, fontWeight: 800, marginTop: 10 }}>
          Not authorised
        </h1>
        <p className="faint" style={{ marginTop: 6 }}>
          You need check-in policy permission for this centre.
        </p>
      </div>
    );
  }

  const tourRule = rules.find(
    (rule) => rule.rule_type === "REQUIRED_TOUR_ASSIGNMENT",
  );
  const activeCertificateRules = new Set(
    rules
      .filter(
        (rule) => rule.rule_type === "REQUIRED_CERTIFICATE" && rule.is_active,
      )
      .map((rule) => rule.certificate_type_id),
  );

  function saveRule(
    body: Parameters<typeof upsert.mutate>[0],
    success: string,
  ) {
    upsert.mutate(body, {
      onSuccess: () => toast.success(success),
      onError: () => toast.error("Could not update check-in policy"),
    });
  }

  function toggleTour() {
    if (!centreId) return;
    saveRule(
      {
        centre_id: centreId,
        rule_type: "REQUIRED_TOUR_ASSIGNMENT",
        is_active: !tourRule?.is_active,
        certificate_type_id: null,
        effective_from: null,
        effective_to: null,
      },
      tourRule?.is_active ? "Tour gate disabled" : "Tour gate enabled",
    );
  }

  function toggleCertificate(certificateTypeId: string) {
    if (!centreId) return;
    const current = rules.find(
      (rule) =>
        rule.rule_type === "REQUIRED_CERTIFICATE" &&
        rule.certificate_type_id === certificateTypeId,
    );
    const nextActive = !activeCertificateRules.has(certificateTypeId);
    saveRule(
      {
        centre_id: centreId,
        rule_type: "REQUIRED_CERTIFICATE",
        certificate_type_id: certificateTypeId,
        is_active: nextActive,
        effective_from: current?.effective_from ?? null,
        effective_to: current?.effective_to ?? null,
      },
      nextActive ? "Certificate gate enabled" : "Certificate gate disabled",
    );
  }

  return (
    <div className="page fade-in field-sheet field-sheet-form">
      <div className="page-head">
        <div>
          <div className="eyebrow">Settings</div>
          <h1 className="title">Check-in policy</h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            Choose which checks operators must pass before attendance is
            recorded at {centre?.name ?? "this centre"}.
          </p>
        </div>
      </div>

      <section className="card card-pad" style={{ maxWidth: 760 }}>
        <div className="row" style={{ gap: 10, alignItems: "flex-start" }}>
          <Icon name="id" style={{ color: "var(--indigo)" }} />
          <div>
            <h2 className="sec" style={{ margin: 0 }}>
              Required gates
            </h2>
            <p className="faint" style={{ margin: "4px 0 0", fontSize: 12.5 }}>
              Gates apply to manual and QR check-in. Pool seva appears as
              context only and never blocks attendance.
            </p>
          </div>
        </div>

        <label
          className="row"
          style={{ gap: 10, marginTop: 20, alignItems: "flex-start" }}
        >
          <input
            type="checkbox"
            checked={Boolean(tourRule?.is_active)}
            onChange={toggleTour}
            disabled={rulesLoading || upsert.isPending}
          />
          <span>
            <strong style={{ display: "block" }}>
              Require active Tour assignment
            </strong>
            <span className="faint" style={{ fontSize: 12 }}>
              Sevadar must have an active assignment to an active TOUR event for
              today.
            </span>
          </span>
        </label>

        <div style={{ marginTop: 22 }}>
          <h3 style={{ fontSize: 14, margin: 0 }}>Required certificates</h3>
          {certificatesLoading && (
            <p className="faint" style={{ fontSize: 12 }}>
              Loading certificate types…
            </p>
          )}
          {!certificatesLoading && certificateTypes.length === 0 && (
            <p className="faint" style={{ fontSize: 12 }}>
              Create certificate types before adding certificate gates.
            </p>
          )}
          <div style={{ display: "grid", gap: 10, marginTop: 10 }}>
            {certificateTypes.map((certificate) => (
              <label
                key={certificate.id}
                className="row"
                style={{ gap: 10, alignItems: "flex-start" }}
              >
                <input
                  type="checkbox"
                  checked={activeCertificateRules.has(certificate.id)}
                  onChange={() => toggleCertificate(certificate.id)}
                  disabled={rulesLoading || upsert.isPending}
                />
                <span>
                  <strong style={{ display: "block" }}>
                    {certificate.name}
                  </strong>
                  <span className="faint" style={{ fontSize: 12 }}>
                    {certificate.code ? `${certificate.code} · ` : ""}Missing or
                    expired records block check-in.
                  </span>
                </span>
              </label>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
