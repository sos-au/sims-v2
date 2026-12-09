"use client";

import { SectionSurface as SimsSectionSurface } from "@/components/ui/material-controls";
import * as React from "react";
import { feedback } from "@/lib/feedback";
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
      <div className="page fade-in field-sheet field-sheet-list settings-detail-page">
        <div className="page-head">
          <div>
            <h1 className="title">Check-in Policy</h1>
            <p className="subtitle settings-detail-intro">
              Choose which checks operators must pass before attendance is
              recorded at {centre?.name ?? "this centre"}.
            </p>
          </div>
        </div>
        <SimsSectionSurface className="settings-detail-card settings-unauthorised card card-pad">
          <Icon name="settings" className="settings-muted-icon" />
          <h2 className="settings-section-title">Not authorised</h2>
          <p className="settings-help">
            You need check-in policy permission for this centre.
          </p>
        </SimsSectionSurface>
      </div>
    );
  }

  const tourRule = rules.find(
    (rule) => rule.rule_type === "REQUIRED_TOUR_ASSIGNMENT",
  );
  const activeSevaRule = rules.find(
    (rule) => rule.rule_type === "REQUIRED_ACTIVE_SEVA",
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
      onSuccess: () => feedback.success(success),
      onError: (error: unknown) =>
        feedback.errorFrom(error, {
          title: "Could not update check-in policy",
          description: "Try again.",
        }),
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

  function toggleActiveSeva() {
    if (!centreId) return;
    saveRule(
      {
        centre_id: centreId,
        rule_type: "REQUIRED_ACTIVE_SEVA",
        is_active: !activeSevaRule?.is_active,
        certificate_type_id: null,
        effective_from: null,
        effective_to: null,
      },
      activeSevaRule?.is_active
        ? "Active seva rule disabled"
        : "Active seva rule enabled",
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
    <div className="page fade-in field-sheet field-sheet-list settings-detail-page">
      <div className="page-head">
        <div>
          <h1 className="title">Check-in Policy</h1>
          <p className="subtitle settings-detail-intro">
            Choose which checks operators must pass before attendance is
            recorded at {centre?.name ?? "this centre"}.
          </p>
        </div>
      </div>

      <SimsSectionSurface
        className="settings-detail-card card card-pad"
        style={{ maxWidth: 760 }}
      >
        <div className="settings-section-intro">
          <div>
            <h2 className="settings-section-title">Required gates</h2>
            <p className="settings-help">
              Gates apply to manual and QR check-in. Pool seva appears as
              context only and never blocks attendance.
            </p>
          </div>
        </div>

        <label className="settings-policy-row">
          <input
            className="settings-checkbox"
            type="checkbox"
            checked={Boolean(tourRule?.is_active)}
            onChange={toggleTour}
            disabled={rulesLoading || upsert.isPending}
          />
          <span className="settings-policy-copy">
            <strong>Require active Tour assignment</strong>
            <span className="settings-help">
              Applies only while a Master Tour is running at this centre. The
              Tour needs both a start and an end date, and today must fall
              inside them, counting the first and last day, in this centre’s
              timezone. On every other day this rule lets check-ins through.
            </span>
          </span>
        </label>

        <label className="settings-policy-row">
          <input
            className="settings-checkbox"
            type="checkbox"
            checked={Boolean(activeSevaRule?.is_active)}
            onChange={toggleActiveSeva}
            disabled={rulesLoading || upsert.isPending}
          />
          <span className="settings-policy-copy">
            <strong>Active seva needed to record attendance</strong>
            <span className="settings-help">
              Blocks QR check-in and Manual Attendance for a sevadar with no
              active seva. Any seva on a running event counts, including Pool. A
              manual entry is checked against the day it records. Imports,
              check-out, corrections and voids are not blocked.
            </span>
          </span>
        </label>

        <div className="settings-policy-group">
          <h3 className="settings-subsection-title">Required certificates</h3>
          {certificatesLoading && (
            <p className="settings-help">Loading certificate types…</p>
          )}
          {!certificatesLoading && certificateTypes.length === 0 && (
            <p className="settings-help">
              Create certificate types before adding certificate gates.
            </p>
          )}
          <div className="settings-policy-list">
            {certificateTypes.map((certificate) => (
              <label key={certificate.id} className="settings-policy-row">
                <input
                  className="settings-checkbox"
                  type="checkbox"
                  checked={activeCertificateRules.has(certificate.id)}
                  onChange={() => toggleCertificate(certificate.id)}
                  disabled={rulesLoading || upsert.isPending}
                />
                <span className="settings-policy-copy">
                  <strong>{certificate.name}</strong>
                  <span className="settings-help">
                    Missing or expired records block check-in.
                  </span>
                </span>
              </label>
            ))}
          </div>
        </div>
      </SimsSectionSurface>
    </div>
  );
}
