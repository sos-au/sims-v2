"use client";

/**
 * Sevadar profile — FULL PAGE (not a drawer), faithful port of the prototype's
 * Profile. Fetches enriched sevadar detail by id, including emergency contacts,
 * certificates and languages. The ID Card tab shows card status, event history
 * and QR credential controls. Printed card images remain available in the register.
 */
import * as React from "react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import {
  Avatar,
  Badge,
  Field,
  GenderTag,
  fullName,
  inputStyle,
  roleLabel,
} from "@/components/primitives";
import { fileUrl } from "@/lib/api";
import { auditLogHref } from "@/lib/audit-display";
import {
  downloadSevadarProfilePdf,
  useResetQrCode,
  useUndoQrReset,
  useSevadar,
  useUpdateSevadar,
  useCertTypeCatalog,
  useUploadSevadarPhoto,
} from "@/lib/people-api";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { displayReference } from "@/lib/id-display";
import { useAllIdCards, useIdCard, useIssueIdCard } from "@/lib/id-cards-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { Can } from "@/components/can";
import {
  dateInputStyle,
  PRESETS,
  presetRange,
  type Preset,
} from "@/lib/attendance-range";
import {
  useDeleteSevadarDocument,
  useDocumentTypes,
  useSevadarDocuments,
  useUploadSevadarDocument,
} from "@/lib/sevadar-documents-api";
import { useUploadCertificateEvidence } from "@/lib/certificate-evidence-api";
import { useSevaList } from "@/lib/seva-api";
import {
  useAttendance,
  useAttendanceToday,
  useCheckoutAttendance,
  useCorrectAttendance,
  useRecordAttendance,
  useVoidAttendance,
} from "@/lib/attendance-api";
import {
  ATTENDANCE_CORRECT_ACTION_LABEL,
  ATTENDANCE_VOID_ACTION_LABEL,
} from "@/lib/attendance-labels";
import {
  formatDisplayDate,
  formatDisplayTime,
  getTodayIsoDate,
} from "@/lib/utils";
import { SevaDialog } from "@/components/sevadars/seva-dialog";
import { FinishSevaDialog } from "@/components/sevadars/finish-seva-dialog";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";
import {
  PlacementVisitBadge,
  PlacementsSection,
  PlacementsSummary,
} from "@/components/sevadars/placements-section";
import {
  HeadshotEditor,
  type HeadshotSelection,
} from "@/components/sevadars/headshot-editor";
import PersonDeleteDialog from "@/components/person-delete-dialog";
import { CertificateVerifyToggle } from "@/components/sevadars/certificate-verify-toggle";
import type {
  AttendanceRecord,
  CertItem,
  EmergencyContact,
  SevadarDetail,
  SevaRecord,
} from "@/lib/api-types";

const TABS = [
  "Overview",
  "Certs & Languages",
  "Seva history",
  "Placements",
  "Attendance",
  "Documents",
  "ID Card",
] as const;
type Tab = (typeof TABS)[number];

const STATUS_LABEL: Record<string, string> = {
  Active: "Active",
  Cancelled: "Cancelled",
  "On Break": "On Break",
  Pipeline: "Pipeline",
  Closed: "Closed",
  Blocked: "Blocked",
};

function statusBadge(s: string) {
  const label = STATUS_LABEL[s] ?? s;
  if (s === "Active")
    return (
      <Badge kind="gray" dot="var(--indigo)">
        {label}
      </Badge>
    );
  return (
    <Badge kind="gray" dot="var(--ink-faint)">
      {label}
    </Badge>
  );
}

/**
 * Check-in / check-out toggle. Shows "Check out" while a session is open,
 * otherwise "Check in now" — you can check in and out multiple times a day.
 */
function CheckInButton({ sevadarId }: { sevadarId: string }) {
  const { data: today } = useAttendanceToday(sevadarId);
  const checkIn = useRecordAttendance(sevadarId);
  const checkout = useCheckoutAttendance(sevadarId);
  const checkedIn = today?.status === "CHECKED_IN";
  const busy = checkIn.isPending || checkout.isPending;

  const act = () => {
    if (checkedIn)
      checkout.mutate(undefined, {
        onSuccess: () => feedback.success("Checked out"),
        onError: (e: unknown) =>
          feedback.errorFrom(e, {
            title: "Could not check out",
            description: "Try again.",
          }),
      });
    else
      checkIn.mutate(
        {},
        {
          onSuccess: () => feedback.success("Checked in"),
          onError: (e: unknown) =>
            feedback.errorFrom(e, {
              title: "Could not check in",
              description: "Try again.",
            }),
        },
      );
  };

  return (
    <button
      className={`btn btn-sm sevadar-check-in ${checkedIn ? "is-checked-in" : ""}`}
      onClick={act}
      disabled={busy}
    >
      <Icon
        name={checkedIn ? "clock" : "check"}
        style={{ width: 15, height: 15 }}
      />{" "}
      {busy ? "Saving…" : checkedIn ? "Check out" : "Check in now"}
    </button>
  );
}

export default function SevadarProfilePage() {
  const params = useParams<{ sevadarId: string }>();
  const { centre, centres } = useCentre();
  const { canInCentre } = useCurrentUser();
  const { data: s, isLoading, isError } = useSevadar(params.sevadarId);
  const router = useRouter();
  const [showDelete, setShowDelete] = React.useState(false);
  const search = useSearchParams();
  // Deep link to a specific tab (e.g. the Attendance screen's "Check in"
  // links land straight on ?tab=Attendance instead of Overview).
  const tabParam = search.get("tab");
  const initialTab: Tab = (TABS as readonly string[]).includes(tabParam ?? "")
    ? (tabParam as Tab)
    : "Overview";
  const [tab, setTab] = React.useState<Tab>(initialTab);
  const [exportingPdf, setExportingPdf] = React.useState(false);

  // Context-aware back link: pages that link here (e.g. the waitlist detail) can
  // pass ?from=<path>&fromLabel=<text> so "back" returns where the user came from.
  // Only internal paths are honoured (guards against open-redirect via the param).
  const fromParam = search.get("from");
  const safeFrom =
    fromParam && fromParam.startsWith("/") && !fromParam.startsWith("//")
      ? fromParam
      : null;
  const backHref = safeFrom ?? "/sevadars";
  const backLabel = safeFrom
    ? search.get("fromLabel") || "Back"
    : "All sevadars";

  const [photoOpen, setPhotoOpen] = React.useState(false);

  // Profile photo belongs to Sevadar workflow; storage resolves through linked Sangat.
  const uploadPhoto = useUploadSevadarPhoto(s?.id ?? "");
  const onPhotoUpload = (selection: HeadshotSelection) => {
    uploadPhoto.mutate(selection, {
      onSuccess: () => feedback.success("Photo updated"),
      onError: () => feedback.error("Could not upload photo"),
    });
  };

  if (!s) {
    return (
      <div className="page page-wide fade-in field-sheet field-sheet-profile">
        <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
          <Link className="btn btn-ghost btn-sm" href={backHref}>
            <Icon name="chevLeft" style={{ width: 15, height: 15 }} />{" "}
            {backLabel}
          </Link>
        </div>
        <div className="empty card card-pad" style={{ padding: "60px 30px" }}>
          <span className="faint">
            {isError
              ? "Sevadar not found."
              : isLoading
                ? "Loading sevadar…"
                : "Sevadar not found."}
          </span>
        </div>
      </div>
    );
  }

  const showPlacements =
    Boolean(s.centre_id) && s.profile_kind !== "HOSTED_GUEST";
  const visibleTabs = TABS.filter((t) => t !== "Placements" || showPlacements);
  const centreName = s.centre_name ?? "";
  const displayTimeZone =
    centres.find((item) => item.id === s.centre_id)?.timezone ??
    centre?.timezone;
  const name = fullName(s.first_name, s.last_name);
  const canExportProfile = canInCentre("sevadar.profile.export", s.centre_id);
  const canWrite = canInCentre("sevadar.write", s.centre_id);
  const since = s.seva_continuous_start_date
    ? s.seva_continuous_start_date.slice(0, 4)
    : null;

  return (
    <div className="page page-wide fade-in field-sheet field-sheet-profile">
      {/* breadcrumb */}
      <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
        <Link className="btn btn-ghost btn-sm" href={backHref}>
          <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> {backLabel}
        </Link>
        <span className="faint">/</span>
        <span className="muted" style={{ fontWeight: 600 }}>
          {name}
        </span>
      </div>

      {/* header card */}
      <div
        className="card sevadar-profile-header"
        style={{ overflow: "hidden", marginBottom: 20 }}
      >
        <div
          className="sevadar-profile-hero"
          style={{
            padding: "24px 28px 0",
          }}
        >
          <div
            className="row sevadar-profile-hero-row"
            style={{ gap: 18, paddingBottom: 20, alignItems: "flex-start" }}
          >
            <div style={{ position: "relative", flexShrink: 0 }}>
              <button
                type="button"
                aria-label={s.photo_url ? "View photo full size" : undefined}
                onClick={() => s.photo_url && setPhotoOpen(true)}
                style={{
                  border: "none",
                  padding: 0,
                  background: "none",
                  cursor: s.photo_url ? "zoom-in" : "default",
                  borderRadius: 14,
                  display: "block",
                }}
              >
                <Avatar
                  name={name}
                  size={84}
                  square
                  src={fileUrl(s.photo_url)}
                  tone="brand"
                />
              </button>
              <HeadshotEditor
                name={name}
                onUpload={onPhotoUpload}
                disabled={uploadPhoto.isPending}
                style={{
                  position: "absolute",
                  right: -4,
                  bottom: -4,
                  width: 26,
                  height: 26,
                  borderRadius: "50%",
                  background: "var(--surface)",
                  color: "var(--indigo)",
                  display: "grid",
                  placeItems: "center",
                  boxShadow: "var(--shadow-sm)",
                  border: "1px solid var(--line)",
                  cursor: "pointer",
                  padding: 0,
                }}
              >
                <Icon name="upload" style={{ width: 13, height: 13 }} />
              </HeadshotEditor>
            </div>
            <div className="grow" style={{ flex: 1 }}>
              <div className="row" style={{ gap: 10 }}>
                <h1 className="sevadar-profile-name">{name}</h1>
                <GenderTag g={s.gender} />
              </div>
              <div
                className="row sevadar-profile-meta"
                style={{
                  gap: 14,
                  marginTop: 8,
                  fontSize: 13,
                  color: "oklch(0.82 0.02 262)",
                  flexWrap: "wrap",
                }}
              >
                <span>
                  {displayReference(s.human_ref, s.simsv1_sevadar_id)}
                </span>
                {s.current_seva && (
                  <>
                    <span>·</span>
                    <span>
                      {s.current_seva.category} → {s.current_seva.area}
                    </span>
                  </>
                )}
                {since && (
                  <>
                    <span>·</span>
                    <span>Sevadar since {since}</span>
                  </>
                )}
              </div>
              <div className="row" style={{ gap: 8, marginTop: 14 }}>
                {statusBadge(s.status)}
                {s.centre_id && s.profile_kind !== "HOSTED_GUEST" ? (
                  <PlacementVisitBadge
                    sevadarId={s.id}
                    homeCentreId={s.centre_id}
                  />
                ) : null}
              </div>
              {s.status === "Pipeline" && (
                <p
                  className="faint"
                  style={{ fontSize: 12.5, margin: "8px 0 0" }}
                >
                  Pipeline profile — complete the required fields to activate
                  this Sevadar.
                </p>
              )}
            </div>
            <div className="row sevadar-profile-actions" style={{ gap: 8 }}>
              {canExportProfile && (
                <button
                  className="btn btn-sm sevadar-profile-action"
                  disabled={exportingPdf}
                  onClick={async () => {
                    setExportingPdf(true);
                    try {
                      await withTotpStepUp(() =>
                        downloadSevadarProfilePdf(s.id),
                      );
                    } catch {
                      feedback.error("Could not download profile PDF");
                    } finally {
                      setExportingPdf(false);
                    }
                  }}
                >
                  <Icon name="download" style={{ width: 15, height: 15 }} />{" "}
                  {exportingPdf ? "Exporting…" : "PDF"}
                </button>
              )}
              <Can permission="attendance.write" centreId={s.centre_id}>
                <CheckInButton sevadarId={s.id} />
              </Can>
              {canInCentre("audit.read", s.centre_id) &&
                (s.human_ref || s.simsv1_sevadar_id != null) && (
                  <Link
                    className="btn btn-sm"
                    href={auditLogHref(
                      "sevadar",
                      s.human_ref ??
                        (s.simsv1_sevadar_id != null
                          ? `#${s.simsv1_sevadar_id}`
                          : null),
                    )}
                    style={{
                      color: "white",
                      background: "oklch(0.42 0.05 262)",
                    }}
                  >
                    <Icon name="history" style={{ width: 15, height: 15 }} />{" "}
                    History
                  </Link>
                )}
              <Link
                className="btn btn-sm sevadar-profile-action"
                href={`/sevadars/${s.id}/edit`}
              >
                <Icon name="edit" style={{ width: 15, height: 15 }} /> Edit
              </Link>
              {canInCentre("person.delete", s.centre_id) && (
                <button
                  type="button"
                  className="btn btn-danger btn-sm"
                  onClick={() => setShowDelete(true)}
                >
                  <Icon name="trash" style={{ width: 15, height: 15 }} /> Delete
                  permanently
                </button>
              )}
            </div>
          </div>
          <div
            className="tabs sevadar-profile-tabs"
            role="tablist"
            aria-label="Sevadar profile sections"
          >
            {visibleTabs.map((t) => (
              <button
                key={t}
                type="button"
                role="tab"
                aria-selected={tab === t}
                onClick={() => setTab(t)}
                className={`tab ${tab === t ? "on" : ""}`}
              >
                {t}
                {t === "Documents" &&
                  (s.missing_required_documents?.length ?? 0) > 0 && (
                    <span
                      title={`Missing: ${s.missing_required_documents.join(", ")}`}
                      style={{
                        marginLeft: 6,
                        width: 8,
                        height: 8,
                        borderRadius: "50%",
                        background: "var(--danger, oklch(0.6 0.2 25))",
                        display: "inline-block",
                      }}
                    />
                  )}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* body */}
      <div className="fade-in" key={tab}>
        {tab === "Overview" && (
          <Overview
            s={s}
            centreName={centreName}
            timeZone={displayTimeZone}
            onGoPlacements={() => setTab("Placements")}
          />
        )}
        {tab === "Certs & Languages" && (
          <CertsLangs
            sevadarId={s.id}
            centreId={s.centre_id}
            languages={s.languages ?? []}
            certificates={s.certificates ?? []}
            canWrite={canWrite}
          />
        )}
        {tab === "Seva history" && (
          <SevaHistory sevadarId={s.id} timeZone={displayTimeZone} />
        )}
        {tab === "Placements" && showPlacements && s.centre_id && (
          <PlacementsSection
            sevadarId={s.id}
            homeCentreId={s.centre_id}
            homeCentreName={centreName}
          />
        )}
        {tab === "Attendance" && s.centre_id && (
          <Attendance
            sevadarId={s.id}
            centreId={s.centre_id}
            timeZone={displayTimeZone}
          />
        )}
        {tab === "Documents" && (
          <Documents
            sevadarId={s.id}
            centreId={s.centre_id}
            missingRequired={s.missing_required_documents ?? []}
          />
        )}
        {tab === "ID Card" && (
          <IdCardPanel s={s} name={name} centreName={centreName} />
        )}
      </div>
      <PersonDeleteDialog
        open={showDelete}
        type="SEVADAR"
        personId={s.id}
        onOpenChange={setShowDelete}
        onComplete={() => router.push(`/sangat/${s.sangat_id}`)}
      />

      {photoOpen && s.photo_url && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Photo full size"
          onClick={() => setPhotoOpen(false)}
          onKeyDown={(e) => e.key === "Escape" && setPhotoOpen(false)}
          tabIndex={-1}
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 1000,
            background: "rgba(0,0,0,0.75)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            style={{
              position: "relative",
              maxWidth: "90vw",
              maxHeight: "90vh",
            }}
          >
            <button
              type="button"
              aria-label="Close photo"
              onClick={() => setPhotoOpen(false)}
              style={{
                position: "absolute",
                top: -12,
                right: -12,
                width: 32,
                height: 32,
                borderRadius: "50%",
                background: "var(--surface)",
                border: "1px solid var(--line)",
                cursor: "pointer",
                display: "grid",
                placeItems: "center",
                boxShadow: "var(--shadow-sm)",
                zIndex: 1,
              }}
            >
              <Icon name="x" style={{ width: 14, height: 14 }} />
            </button>
            <img
              src={fileUrl(s.photo_url)}
              alt={name}
              style={{
                display: "block",
                maxWidth: "90vw",
                maxHeight: "85vh",
                borderRadius: 12,
                objectFit: "contain",
              }}
            />
          </div>
        </div>
      )}
    </div>
  );
}

function Section({
  title,
  children,
  action,
  headingClassName,
}: {
  title: string;
  children: React.ReactNode;
  action?: React.ReactNode;
  headingClassName?: string;
}) {
  return (
    <div className="sevadar-profile-section" style={{ marginBottom: 22 }}>
      <div
        className={`row sevadar-profile-section-heading ${headingClassName ?? ""}`}
        style={{ justifyContent: "space-between", marginBottom: 11 }}
      >
        <h2 className="sec" style={{ fontSize: 14 }}>
          {title}
        </h2>
        {action}
      </div>
      {children}
    </div>
  );
}

function Row({
  label,
  value,
  icon,
}: {
  label: string;
  value: React.ReactNode;
  icon?: string;
}) {
  return (
    <div
      className="row sevadar-profile-row"
      style={{
        gap: 12,
        padding: "9px 0",
        borderBottom: "1px solid var(--line-soft)",
      }}
    >
      <span
        className="row faint"
        style={{ fontSize: 13, width: 150, gap: 8, flexShrink: 0 }}
      >
        {icon && <Icon name={icon} style={{ width: 15, height: 15 }} />}
        {label}
      </span>
      <span style={{ fontSize: 13.5, fontWeight: 600, color: "var(--ink)" }}>
        {value}
      </span>
    </div>
  );
}

function contactPreferenceLabel(value: string | null | undefined): string {
  if (value === "YES") return "Yes";
  if (value === "NO") return "No";
  return "—";
}

function Overview({
  s,
  centreName,
  timeZone,
  onGoPlacements,
}: {
  s: SevadarDetail;
  centreName: string;
  timeZone?: string;
  onGoPlacements: () => void;
}) {
  const age = s.birth_year
    ? Number(getTodayIsoDate(timeZone).slice(0, 4)) - s.birth_year
    : null;
  return (
    <div className="sevadar-profile-grid">
      <div>
        <Section title="Personal details">
          <Row label="Title" value={s.title ?? "—"} />
          <Row
            label="Full name"
            value={fullName(s.first_name, s.last_name)}
            icon="user"
          />
          <Row label="Middle name" value={s.middle_name ?? "—"} />
          {s.preferred_name && (
            <Row label="Preferred name" value={s.preferred_name} />
          )}
          <Row label="Gender" value={s.gender ?? "—"} />
          <Row
            label="Birth year"
            value={
              s.birth_year
                ? `${s.birth_year}${age ? ` · ${age} yrs` : ""}`
                : "—"
            }
          />
          <Row label="Mobile" value={s.mobile ?? "—"} icon="phone" />
          <Row label="Alt. phone" value={s.alt_phone ?? "—"} icon="phone" />
          <Row label="Email" value={s.email ?? "—"} icon="mail" />
          <Row
            label="Contact preference"
            value={contactPreferenceLabel(s.contact_preference)}
          />
          <Row label="Suburb" value={s.suburb ?? "—"} icon="mapPin" />
          <Row label="Centre" value={centreName || "—"} icon="mapPin" />
          <Row label="SIMS v1 card ID" value={s.card_id ?? "—"} />
          <Row label="Sangat comments" value={s.comments ?? "—"} />
        </Section>

        <div style={{ marginTop: 22 }}>
          <EmergencyContacts contacts={s.emergency_contacts ?? []} age={age} />
        </div>
      </div>
      <div>
        <Section title="Seva &amp; status">
          <Row label="Status" value={STATUS_LABEL[s.status] ?? s.status} />
          <Row label="Role" value={roleLabel(s.role)} />
          <Row
            label="Current seva"
            value={s.current_seva?.area ? s.current_seva.area : "None"}
          />
          <Row label="Occupation" value={s.current_occupation ?? "—"} />
          <Row
            label="Relevant work experience"
            value={
              s.relevant_experience_yrs != null
                ? `${s.relevant_experience_yrs} years`
                : "—"
            }
          />
          <Row label="Initiated" value={s.is_initiated ? "Yes" : "No"} />
          <Row
            label="Induction completed"
            value={
              s.induction_completed
                ? s.induction_completed_at
                  ? `Yes · ${formatDisplayDate(s.induction_completed_at, timeZone) ?? "—"}`
                  : "Yes"
                : "No"
            }
          />
        </Section>

        {s.centre_id && s.profile_kind !== "HOSTED_GUEST" ? (
          <div style={{ marginTop: 22 }}>
            <PlacementsSummary
              sevadarId={s.id}
              homeCentreId={s.centre_id}
              homeCentreName={centreName}
              onViewAll={onGoPlacements}
            />
          </div>
        ) : null}

        <div style={{ marginTop: 22 }}>
          <Section title="Sangat link">
            <div
              className="card card-pad"
              style={{
                padding: "14px",
                background: "var(--indigo-tint2)",
                borderColor: "var(--indigo-tint)",
              }}
            >
              <div className="row" style={{ gap: 10 }}>
                <Icon
                  name="sangat"
                  style={{
                    color: "var(--indigo)",
                    width: 22,
                    height: 22,
                    flexShrink: 0,
                  }}
                />
                <div>
                  <Link
                    className="btn btn-ghost btn-sm"
                    href={`/sangat/${s.sangat_id}`}
                  >
                    Sangat ID {s.sangat_human_ref ?? "—"}
                  </Link>
                </div>
              </div>
            </div>
          </Section>
        </div>

        {s.general_comments && (
          <div style={{ marginTop: 22 }}>
            <Section title="Comments">
              <div
                className="card card-pad"
                style={{ padding: "13px 15px", background: "var(--surface-2)" }}
              >
                <p
                  style={{
                    margin: 0,
                    fontSize: 13.5,
                    lineHeight: 1.55,
                    color: "var(--ink-soft)",
                  }}
                >
                  {s.general_comments}
                </p>
              </div>
            </Section>
          </div>
        )}
      </div>
    </div>
  );
}

const RELATIONSHIP_LABEL: Record<string, string> = {
  PARENT: "Parent",
  SPOUSE: "Spouse",
  SIBLING: "Sibling",
  CHILD: "Child",
  FAMILY: "Family",
  FRIEND: "Friend",
  OTHER: "Other",
};

/**
 * Emergency contacts — primary first, then parents/others. For sevadars under
 * 14 a parent/guardian contact is required, so we surface a notice and tint the
 * parent cards (mirrors the legacy "Parents Contact Information (<14)" block).
 */
function EmergencyContacts({
  contacts,
  age,
}: {
  contacts: EmergencyContact[];
  age: number | null;
}) {
  const minor = age !== null && age < 14;
  const sorted = [...contacts].sort(
    (a, b) => Number(b.is_primary) - Number(a.is_primary),
  );
  return (
    <Section title="Emergency contacts">
      {minor && (
        <div
          className="row"
          style={{
            gap: 8,
            fontSize: 12.5,
            fontWeight: 700,
            color: "oklch(0.46 0.12 60)",
            background: "var(--warn-tint)",
            border: "1px solid var(--rotate-line)",
            borderRadius: 8,
            padding: "8px 11px",
            marginBottom: 10,
          }}
        >
          <Icon
            name="warning"
            style={{ width: 15, height: 15, flexShrink: 0 }}
          />
          Under 14 — a parent or guardian contact is required.
        </div>
      )}
      {sorted.length === 0 ? (
        <div className="card card-pad">
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            No emergency contacts recorded for this sevadar.
          </p>
        </div>
      ) : (
        <div className="col" style={{ gap: 10 }}>
          {sorted.map((c, i) => {
            const highlight = minor && c.relationship === "PARENT";
            return (
              <div
                key={c.name + i}
                className="card card-pad"
                style={{
                  padding: "13px 15px",
                  ...(highlight
                    ? {
                        borderColor: "var(--indigo-tint)",
                        background: "var(--indigo-tint2)",
                      }
                    : {}),
                }}
              >
                <div
                  className="row"
                  style={{ justifyContent: "space-between", gap: 10 }}
                >
                  <div style={{ minWidth: 0 }}>
                    <div className="row" style={{ gap: 8 }}>
                      <span
                        style={{
                          fontWeight: 700,
                          fontSize: 13.5,
                          color: "var(--ink)",
                        }}
                      >
                        {c.name}
                      </span>
                      {c.is_primary && <Badge kind="ok">Primary</Badge>}
                    </div>
                    <div
                      className="faint"
                      style={{ fontSize: 12, marginTop: 3 }}
                    >
                      {RELATIONSHIP_LABEL[c.relationship ?? ""] ??
                        c.relationship ??
                        "Contact"}
                      {c.phone ? ` · ${c.phone}` : ""}
                    </div>
                    {c.notes && (
                      <div
                        className="muted"
                        style={{ fontSize: 12.5, marginTop: 4 }}
                      >
                        {c.notes}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Section>
  );
}

type CertificateBadge = {
  kind: "ok" | "warn" | "danger" | "gray";
  label: string;
};

const CERT_BADGE: Record<string, CertificateBadge> = {
  VALID: { kind: "ok", label: "Valid" },
  EXPIRING: { kind: "warn", label: "Expiring" },
  EXPIRED: { kind: "danger", label: "Expired" },
  NONE: { kind: "gray", label: "No expiry" },
  PENDING: { kind: "warn", label: "Pending" },
  WAIVED: { kind: "gray", label: "Waived" },
};

export function certificateBadge(
  status: string | null | undefined,
): CertificateBadge {
  const key = status?.trim().toUpperCase() ?? "";
  // Sighted/Not sighted is retired — treat legacy values as expiry-unknown.
  if (key === "NOT_SIGHTED" || key === "SIGHTED") {
    return CERT_BADGE.NONE;
  }
  return (
    CERT_BADGE[key] ?? { kind: "gray", label: status?.trim() || "Unknown" }
  );
}

interface CertDraft {
  certificate_type_id: string;
  id_number: string;
  expiry_date: string;
  manually_verified: boolean;
  file: File | null;
}

const BLANK_CERT_DRAFT: CertDraft = {
  certificate_type_id: "",
  id_number: "",
  expiry_date: "",
  manually_verified: false,
  file: null,
};

const CERT_SCAN_ACCEPT = ".pdf,.png,.jpg,.jpeg,.doc,.docx";

const certFieldStyle: React.CSSProperties = {
  border: "1px solid var(--line-strong)",
  borderRadius: 9,
  padding: "9px 12px",
  fontSize: 14,
  color: "var(--ink)",
  background: "var(--surface)",
  outline: "none",
  width: "100%",
};

function CertsLangs({
  sevadarId,
  centreId,
  languages,
  certificates,
  canWrite,
}: {
  sevadarId: string;
  centreId: string | null | undefined;
  languages: string[];
  certificates: CertItem[];
  canWrite: boolean;
}) {
  const uploadEvidence = useUploadCertificateEvidence(sevadarId);
  const update = useUpdateSevadar(sevadarId);
  const { data: certCatalog = [] } = useCertTypeCatalog(centreId);
  const [draft, setDraft] = React.useState<CertDraft | null>(null);
  const draftScanRef = React.useRef<HTMLInputElement | null>(null);
  const fileInputRefs = React.useRef<Record<string, HTMLInputElement | null>>(
    {},
  );

  const takenTypeIds = new Set(certificates.map((c) => c.certificate_type_id));

  const addCertificate = async () => {
    if (!draft?.certificate_type_id) {
      feedback.error("Choose a certificate type");
      return;
    }
    // The API replaces the whole list, so resend every existing row alongside
    // the new one or the others are dropped.
    const payload = {
      certificates: [
        ...certificates.map((c) => ({
          certificate_type_id: c.certificate_type_id,
          id_number: c.id_number ?? null,
          expiry_date: c.expiry_date ?? null,
          review_status: "SIGHTED" as const,
          manually_verified: c.manually_verified,
        })),
        {
          certificate_type_id: draft.certificate_type_id,
          id_number: draft.id_number.trim() || null,
          expiry_date: draft.expiry_date || null,
          review_status: "SIGHTED" as const,
          manually_verified: draft.manually_verified,
        },
      ],
    };

    let saved;
    try {
      saved = await update.mutateAsync(payload);
    } catch {
      feedback.error("Could not add certificate");
      return;
    }

    if (draft.file) {
      // Ids are minted fresh by the save, so the scan can only go up after it.
      const typeName = certCatalog.find(
        (c) => c.id === draft.certificate_type_id,
      )?.name;
      const created = (saved.certificates ?? []).find(
        (c) => c.name === typeName,
      );
      if (created?.id) {
        try {
          await uploadEvidence.mutateAsync({
            certificateId: created.id,
            file: draft.file,
          });
        } catch {
          feedback.error("Certificate added, but the scan did not upload");
          setDraft(null);
          return;
        }
      }
    }

    feedback.success("Certificate added");
    setDraft(null);
  };

  return (
    <div className="sevadar-profile-grid">
      <Section title="Languages">
        {languages.length === 0 ? (
          <div className="card card-pad">
            <p className="faint" style={{ fontSize: 13, margin: 0 }}>
              No languages recorded for this sevadar.
            </p>
          </div>
        ) : (
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            {languages.map((lg) => (
              <span key={lg} className="chip" style={{ cursor: "default" }}>
                {lg}
              </span>
            ))}
          </div>
        )}
      </Section>

      <Section
        title="Certificates & licences"
        action={
          canWrite && !draft ? (
            <button
              type="button"
              className="btn btn-soft btn-sm"
              onClick={() => setDraft({ ...BLANK_CERT_DRAFT })}
            >
              <Icon name="plus" /> Add certificate
            </button>
          ) : null
        }
      >
        {draft && (
          <div
            className="card card-pad"
            style={{ padding: "14px 15px", marginBottom: 10 }}
          >
            <div className="col" style={{ gap: 10 }}>
              <select
                style={certFieldStyle}
                aria-label="Certificate type"
                value={draft.certificate_type_id}
                onChange={(e) =>
                  setDraft({ ...draft, certificate_type_id: e.target.value })
                }
              >
                <option value="">Select type…</option>
                {certCatalog.map((c) => (
                  <option
                    key={c.id}
                    value={c.id}
                    disabled={takenTypeIds.has(c.id)}
                  >
                    {c.name}
                  </option>
                ))}
              </select>
              <input
                style={certFieldStyle}
                aria-label="ID or licence number"
                placeholder="ID / licence no."
                value={draft.id_number}
                onChange={(e) =>
                  setDraft({ ...draft, id_number: e.target.value })
                }
              />
              <input
                style={certFieldStyle}
                aria-label="Expiry date"
                type="date"
                value={draft.expiry_date}
                onChange={(e) =>
                  setDraft({ ...draft, expiry_date: e.target.value })
                }
              />
              <select
                style={certFieldStyle}
                aria-label="Verification status"
                value={draft.manually_verified ? "VERIFIED" : "NOT_VERIFIED"}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    manually_verified: e.target.value === "VERIFIED",
                  })
                }
              >
                <option value="NOT_VERIFIED">Not Verified</option>
                <option value="VERIFIED">Verified</option>
              </select>
              <input
                ref={draftScanRef}
                type="file"
                accept={CERT_SCAN_ACCEPT}
                style={{ display: "none" }}
                onChange={(e) =>
                  setDraft({ ...draft, file: e.target.files?.[0] ?? null })
                }
              />
              <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => draftScanRef.current?.click()}
                  title={draft.file?.name}
                >
                  {draft.file ? "Replace scan" : "Upload scan"}
                </button>
                {draft.file && (
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    aria-label="Clear chosen scan"
                    onClick={() => {
                      if (draftScanRef.current) draftScanRef.current.value = "";
                      setDraft({ ...draft, file: null });
                    }}
                  >
                    <Icon name="x" />
                  </button>
                )}
                <div style={{ flex: 1 }} />
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={addCertificate}
                  disabled={update.isPending || uploadEvidence.isPending}
                >
                  Add
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => setDraft(null)}
                  disabled={update.isPending || uploadEvidence.isPending}
                >
                  Cancel
                </button>
              </div>
            </div>
          </div>
        )}
        {certificates.length === 0 && !draft ? (
          <div className="card card-pad">
            <p className="faint" style={{ fontSize: 13, margin: 0 }}>
              No certificates recorded for this sevadar.
            </p>
          </div>
        ) : (
          <div className="col" style={{ gap: 10 }}>
            {certificates.map((c, i) => {
              const badge = certificateBadge(c.status);
              const expiry = formatDisplayDate(c.expiry_date);
              const scanHref = c.file_id
                ? fileUrl(`/api/v1/files/${c.file_id}`)
                : null;
              return (
                <div
                  key={c.id ?? c.name + i}
                  className="card card-pad"
                  style={{ padding: "13px 15px" }}
                >
                  <div
                    className="row"
                    style={{ justifyContent: "space-between", gap: 10 }}
                  >
                    <div style={{ minWidth: 0 }}>
                      <div
                        style={{
                          fontWeight: 700,
                          fontSize: 13.5,
                          color: "var(--ink)",
                        }}
                      >
                        {c.name}
                      </div>
                      <div
                        className="faint"
                        style={{ fontSize: 12, marginTop: 3 }}
                      >
                        {c.id_number ? `No. ${c.id_number}` : "No reference"}
                        {expiry ? ` · expires ${expiry}` : ""}
                        {c.has_evidence ? " · scan on file" : " · no scan"}
                      </div>
                      <div
                        className="row"
                        style={{ gap: 10, marginTop: 8, flexWrap: "wrap" }}
                      >
                        {scanHref ? (
                          <a
                            className="btn btn-ghost btn-sm"
                            href={scanHref}
                            target="_blank"
                            rel="noreferrer"
                          >
                            View scan
                          </a>
                        ) : null}
                        {c.id ? (
                          <>
                            <input
                              ref={(el) => {
                                fileInputRefs.current[c.id] = el;
                              }}
                              type="file"
                              accept=".pdf,.png,.jpg,.jpeg,.doc,.docx"
                              style={{ display: "none" }}
                              onChange={(e) => {
                                const file = e.target.files?.[0];
                                if (!file) return;
                                uploadEvidence.mutate(
                                  { certificateId: c.id, file },
                                  {
                                    onSuccess: () =>
                                      feedback.success(
                                        "Certificate scan uploaded",
                                      ),
                                    onError: () =>
                                      feedback.error("Could not upload scan"),
                                  },
                                );
                                e.target.value = "";
                              }}
                            />
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              disabled={uploadEvidence.isPending}
                              onClick={() =>
                                fileInputRefs.current[c.id]?.click()
                              }
                            >
                              {c.has_evidence ? "Replace scan" : "Upload scan"}
                            </button>
                          </>
                        ) : null}
                      </div>
                    </div>
                    <div
                      className="col"
                      style={{ alignItems: "flex-end", gap: 8 }}
                    >
                      <Badge kind={badge.kind}>{badge.label}</Badge>
                      {c.id ? (
                        <CertificateVerifyToggle
                          sevadarId={sevadarId}
                          certificateId={c.id}
                          certificateName={c.name}
                          verified={c.manually_verified}
                          canWrite={canWrite}
                        />
                      ) : null}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Section>
    </div>
  );
}

function dateRange(h: SevaRecord): string {
  const start = formatDisplayDate(h.start_date) ?? "—";
  const end =
    formatDisplayDate(h.end_date) ?? (h.status === "ACTIVE" ? "present" : "—");
  return `${start} – ${end}`;
}

function durationLabel(from: Date, to: Date): string {
  let months =
    (to.getUTCFullYear() - from.getUTCFullYear()) * 12 +
    (to.getUTCMonth() - from.getUTCMonth());
  if (to.getUTCDate() < from.getUTCDate()) months -= 1;
  months = Math.max(0, months);
  const y = Math.floor(months / 12);
  const m = months % 12;
  if (y && m) return `${y} yr ${m} mo`;
  if (y) return `${y} yr`;
  return `${Math.max(1, m)} mo`;
}

const GAP_TOLERANCE_MS = 60 * 24 * 3600 * 1000; // ignore gaps under ~2 months (seva transitions)

/**
 * True gaps = periods with NO seva at all. Merge all seva intervals
 * (end = end_date, or "now" while active) and flag any hole before an entry's
 * start that the running coverage doesn't cover.
 */
function computeGaps(
  history: SevaRecord[],
  timeZone?: string,
): Map<SevaRecord, { from: Date; to: Date }> {
  const dated = history.filter((h) => h.start_date);
  const asc = [...dated].sort(
    (a, b) =>
      new Date(`${a.start_date}T00:00:00Z`).getTime() -
      new Date(`${b.start_date}T00:00:00Z`).getTime(),
  );
  const now = new Date(`${getTodayIsoDate(timeZone)}T00:00:00Z`);
  const gaps = new Map<SevaRecord, { from: Date; to: Date }>();
  let coverageEnd: Date | null = null;
  for (const e of asc) {
    const start = new Date(`${e.start_date}T00:00:00Z`);
    const end = e.end_date ? new Date(`${e.end_date}T00:00:00Z`) : now;
    if (
      coverageEnd &&
      start.getTime() - coverageEnd.getTime() > GAP_TOLERANCE_MS
    ) {
      gaps.set(e, { from: coverageEnd, to: start });
    }
    if (!coverageEnd || end > coverageEnd) coverageEnd = end;
  }
  return gaps;
}

/**
 * Seva management view — the timeline look, but driven by useSevaList (which
 * carries each seva's id). Header "Add seva" button; each Active entry gets
 * Finish + Edit; closed/past entries get Edit. Add/Edit/Finish open dialogs
 * that mutate and invalidate, refreshing both this list and the profile.
 */
function SevaHistory({
  sevadarId,
  timeZone,
}: {
  sevadarId: string;
  timeZone?: string;
}) {
  const { data: list, isLoading } = useSevaList(sevadarId);
  const [addOpen, setAddOpen] = React.useState(false);
  const [editSeva, setEditSeva] = React.useState<SevaRecord | null>(null);
  const [finishSeva, setFinishSeva] = React.useState<SevaRecord | null>(null);

  const history = list ?? [];
  const gaps = computeGaps(history, timeZone);

  const addButton = (
    <button className="btn btn-primary btn-sm" onClick={() => setAddOpen(true)}>
      <Icon name="plus" style={{ width: 15, height: 15 }} /> Add seva
    </button>
  );

  return (
    <Section title="Seva history" action={addButton}>
      {isLoading ? (
        <div className="card card-pad">
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            Loading seva…
          </p>
        </div>
      ) : history.length === 0 ? (
        <div className="card card-pad">
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            No seva recorded for this sevadar yet. Use “Add seva” to assign one.
          </p>
        </div>
      ) : (
        <div style={{ position: "relative", paddingLeft: 26 }}>
          <div
            style={{
              position: "absolute",
              left: 6,
              top: 6,
              bottom: 14,
              width: 2,
              background: "var(--line)",
            }}
          />
          {history.map((h) => {
            const active = h.status === "ACTIVE";
            const areaLabel = [h.category, h.sub_area ?? h.area]
              .filter(Boolean)
              .join(" · ");
            const gap = gaps.get(h);
            return (
              <React.Fragment key={h.id}>
                <div style={{ position: "relative", marginBottom: 18 }}>
                  <span
                    style={{
                      position: "absolute",
                      left: -26,
                      top: 3,
                      width: 14,
                      height: 14,
                      borderRadius: "50%",
                      background: active ? "var(--indigo)" : "var(--surface)",
                      border:
                        "2px solid " +
                        (active ? "var(--indigo)" : "var(--line-strong)"),
                    }}
                  />
                  <div
                    className="row"
                    style={{
                      gap: 10,
                      flexWrap: "wrap",
                      justifyContent: "space-between",
                    }}
                  >
                    <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
                      <span
                        style={{
                          fontWeight: 800,
                          fontSize: 13.5,
                          color: "var(--ink)",
                        }}
                      >
                        {dateRange(h)}
                      </span>
                      {active && <Badge kind="ok">Active</Badge>}
                      {!active && (
                        <Badge kind="gray">
                          {h.status === "CLOSED" ? "Closed" : "Inactive"}
                        </Badge>
                      )}
                      {h.role && h.role !== "SEVADAR" && (
                        <Badge kind="indigo">{roleLabel(h.role)}</Badge>
                      )}
                    </div>
                    <div className="row" style={{ gap: 6 }}>
                      {active && (
                        <button
                          className="btn btn-ghost btn-sm"
                          onClick={() => setFinishSeva(h)}
                        >
                          <Icon name="flag" style={{ width: 14, height: 14 }} />{" "}
                          Finish
                        </button>
                      )}
                      <button
                        className="btn btn-ghost btn-sm"
                        onClick={() => setEditSeva(h)}
                      >
                        <Icon name="edit" style={{ width: 14, height: 14 }} />{" "}
                        Edit
                      </button>
                    </div>
                  </div>
                  <div className="muted" style={{ fontSize: 13, marginTop: 3 }}>
                    {areaLabel || "Seva"} · {roleLabel(h.role)}
                    {h.event_name ? ` · ${h.event_name}` : ""}
                  </div>
                  {h.comments && (
                    <div
                      style={{
                        marginTop: 8,
                        padding: "6px 10px",
                        borderLeft: "1px solid var(--line-strong)",
                        color: "var(--ink-soft)",
                        fontSize: 13,
                        lineHeight: 1.5,
                        whiteSpace: "pre-wrap",
                        overflowWrap: "anywhere",
                      }}
                    >
                      {h.comments}
                    </div>
                  )}
                </div>
                {gap && (
                  <div style={{ position: "relative", marginBottom: 18 }}>
                    <span
                      style={{
                        position: "absolute",
                        left: -23,
                        top: 2,
                        width: 8,
                        height: 8,
                        borderRadius: "50%",
                        background: "var(--warn)",
                      }}
                    />
                    <div
                      className="row"
                      style={{
                        gap: 8,
                        fontSize: 12.5,
                        fontWeight: 700,
                        color: "oklch(0.46 0.12 60)",
                        background: "var(--warn-tint)",
                        border: "1px dashed var(--rotate-line)",
                        borderRadius: 8,
                        padding: "6px 10px",
                        display: "inline-flex",
                      }}
                    >
                      <Icon name="clock" style={{ width: 14, height: 14 }} />
                      {durationLabel(gap.from, gap.to)} gap — no recorded seva
                    </div>
                  </div>
                )}
              </React.Fragment>
            );
          })}
        </div>
      )}

      <SevaDialog
        open={addOpen}
        onOpenChange={setAddOpen}
        sevadarId={sevadarId}
        timeZone={timeZone}
      />
      <SevaDialog
        open={!!editSeva}
        onOpenChange={(v) => !v && setEditSeva(null)}
        sevadarId={sevadarId}
        seva={editSeva}
        timeZone={timeZone}
      />
      <FinishSevaDialog
        open={!!finishSeva}
        onOpenChange={(v) => !v && setFinishSeva(null)}
        sevadarId={sevadarId}
        seva={finishSeva}
        timeZone={timeZone}
      />
    </Section>
  );
}

function fmtDuration(min: number | null | undefined): string | null {
  if (min == null) return null;
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60);
  const m = min % 60;
  return m ? `${h}h ${m}m` : `${h}h`;
}

const ATT_BADGE: Record<
  AttendanceRecord["source"],
  { kind: "ok" | "indigo" | "gray"; label: string }
> = {
  MANUAL: { kind: "ok", label: "Manual" },
  QR: { kind: "indigo", label: "QR" },
  LEGACY: { kind: "gray", label: "Imported" },
  IMPORT: { kind: "gray", label: "Imported" },
};

function AttStat({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div
      className="card card-pad"
      style={{ padding: "12px 16px", minWidth: 120, flex: "1 1 120px" }}
    >
      <div
        className="faint"
        style={{
          fontSize: 11,
          fontWeight: 700,
          textTransform: "uppercase",
          letterSpacing: "0.04em",
        }}
      >
        {label}
      </div>
      <div
        style={{
          fontSize: 20,
          fontWeight: 800,
          color: "var(--ink)",
          marginTop: 4,
        }}
      >
        {value}
      </div>
    </div>
  );
}

function toAttendanceInputParts(
  value: string | null | undefined,
  timeZone?: string,
): { date: string; time: string } {
  if (!value) return { date: "", time: "12:00" };
  const normalised = value.includes("T") ? value : `${value}T00:00:00`;
  const parsed = /[zZ]|[+-]\d{2}:?\d{2}$/.test(normalised)
    ? new Date(normalised)
    : new Date(`${normalised.replace(" ", "T")}Z`);
  if (Number.isNaN(parsed.getTime())) return { date: "", time: "12:00" };
  const parts = new Intl.DateTimeFormat("en-AU", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(parsed);
  const read = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((part) => part.type === type)?.value ?? "";
  return {
    date: `${read("year")}-${read("month")}-${read("day")}`,
    time: `${read("hour").padStart(2, "0")}:${read("minute").padStart(2, "0")}`,
  };
}

function AttendanceRow({
  record,
  sevadarId,
  timeZone,
  canVoid,
  canCorrect,
}: {
  record: AttendanceRecord;
  sevadarId: string;
  timeZone?: string;
  canVoid: boolean;
  canCorrect: boolean;
}) {
  const voidMutation = useVoidAttendance(sevadarId);
  const correctMutation = useCorrectAttendance(sevadarId);
  const [mode, setMode] = React.useState<"none" | "void" | "correct">("none");
  const [reason, setReason] = React.useState("");
  const startParts = React.useMemo(
    () => toAttendanceInputParts(record.start_time, timeZone),
    [record.start_time, timeZone],
  );
  const endParts = React.useMemo(
    () => toAttendanceInputParts(record.end_time, timeZone),
    [record.end_time, timeZone],
  );
  const [startDate, setStartDate] = React.useState(startParts.date);
  const [startTime, setStartTime] = React.useState(startParts.time);
  const [endDate, setEndDate] = React.useState(endParts.date);
  const [endTime, setEndTime] = React.useState(endParts.time);
  const badge = ATT_BADGE[record.source];
  const dur = fmtDuration(record.duration_minutes);
  const busy = voidMutation.isPending || correctMutation.isPending;
  const fieldStyle: React.CSSProperties = {
    width: "100%",
    height: 30,
    padding: "0 8px",
    borderRadius: 8,
    border: "1px solid var(--line)",
    background: "var(--surface)",
    fontSize: 12.5,
    color: "var(--ink)",
  };

  const resetPanel = () => {
    setMode("none");
    setReason("");
    setStartDate(startParts.date);
    setStartTime(startParts.time);
    setEndDate(endParts.date);
    setEndTime(endParts.time);
  };

  const submitVoid = () => {
    const trimmed = reason.trim();
    if (!trimmed) {
      feedback.error("Enter a reason before voiding");
      return;
    }
    voidMutation.mutate(
      { attendanceId: record.id, body: { reason: trimmed } },
      {
        onSuccess: () => {
          feedback.success("Attendance voided");
          resetPanel();
        },
        onError: () => feedback.error("Could not void attendance"),
      },
    );
  };

  const submitCorrect = () => {
    const trimmed = reason.trim();
    if (!trimmed) {
      feedback.error("Enter a reason before correcting");
      return;
    }
    if (!startDate || !startTime) {
      feedback.error("Start date and time are required");
      return;
    }
    const body: {
      reason: string;
      start_time: string;
      end_time?: string;
    } = {
      reason: trimmed,
      start_time: `${startDate}T${startTime}:00`,
    };
    if (endDate && endTime) body.end_time = `${endDate}T${endTime}:00`;
    correctMutation.mutate(
      { attendanceId: record.id, body },
      {
        onSuccess: () => {
          feedback.success("Attendance corrected");
          resetPanel();
        },
        onError: () => feedback.error("Could not correct attendance"),
      },
    );
  };

  return (
    <div className="card card-pad" style={{ padding: "10px 14px" }}>
      <div
        className="row sevadar-attendance-record-heading"
        style={{
          justifyContent: "space-between",
          gap: 10,
          alignItems: "flex-start",
        }}
      >
        <div style={{ minWidth: 0 }}>
          <div style={{ fontWeight: 700, fontSize: 13.5, color: "var(--ink)" }}>
            {formatDisplayDate(record.start_time, timeZone) ?? "—"}
          </div>
          <div className="faint" style={{ fontSize: 12, marginTop: 2 }}>
            {formatDisplayTime(record.start_time, timeZone) ?? ""}
            {record.end_time
              ? ` – ${formatDisplayTime(record.end_time, timeZone) ?? ""}`
              : ""}
            {dur ? ` · ${dur}` : ""}
            {record.seva_area ? ` · ${record.seva_area}` : ""}
          </div>
        </div>
        <div
          className="row sevadar-attendance-record-actions"
          style={{ gap: 6, flexShrink: 0 }}
        >
          {canCorrect && mode === "none" && (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setMode("correct")}
              disabled={busy}
            >
              {ATTENDANCE_CORRECT_ACTION_LABEL}
            </button>
          )}
          {canVoid && mode === "none" && (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setMode("void")}
              disabled={busy}
            >
              {ATTENDANCE_VOID_ACTION_LABEL}
            </button>
          )}
          <Badge kind={badge.kind}>{badge.label}</Badge>
        </div>
      </div>

      {mode !== "none" && (
        <div
          className="col"
          style={{
            gap: 8,
            marginTop: 12,
            paddingTop: 12,
            borderTop: "1px solid var(--line)",
          }}
        >
          <label className="col" style={{ gap: 4 }}>
            <span className="faint" style={{ fontSize: 12 }}>
              Reason (required)
            </span>
            <textarea
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              rows={2}
              style={{
                ...fieldStyle,
                height: "auto",
                padding: "8px",
                resize: "vertical",
              }}
              placeholder={
                mode === "void"
                  ? "Why should this record be voided?"
                  : "Why are these times being corrected?"
              }
            />
          </label>

          {mode === "correct" && (
            <div
              className="row sevadar-attendance-correction-periods"
              style={{ gap: 8, flexWrap: "wrap" }}
            >
              <label
                className="col sevadar-attendance-correction-period"
                style={{ gap: 4, minWidth: 140 }}
              >
                <span className="faint" style={{ fontSize: 12 }}>
                  Start
                </span>
                <div
                  className="row sevadar-attendance-datetime-fields"
                  style={{ gap: 6 }}
                >
                  <input
                    type="date"
                    aria-label="Corrected start date"
                    value={startDate}
                    onChange={(e) => setStartDate(e.target.value)}
                    style={fieldStyle}
                  />
                  <input
                    type="time"
                    aria-label="Corrected start time"
                    value={startTime}
                    onChange={(e) => setStartTime(e.target.value)}
                    style={fieldStyle}
                  />
                </div>
              </label>
              <label
                className="col sevadar-attendance-correction-period"
                style={{ gap: 4, minWidth: 140 }}
              >
                <span className="faint" style={{ fontSize: 12 }}>
                  End (optional)
                </span>
                <div
                  className="row sevadar-attendance-datetime-fields"
                  style={{ gap: 6 }}
                >
                  <input
                    type="date"
                    aria-label="Corrected end date"
                    value={endDate}
                    onChange={(e) => setEndDate(e.target.value)}
                    style={fieldStyle}
                  />
                  <input
                    type="time"
                    aria-label="Corrected end time"
                    value={endTime}
                    onChange={(e) => setEndTime(e.target.value)}
                    style={fieldStyle}
                  />
                </div>
              </label>
            </div>
          )}

          <div
            className="row sevadar-attendance-confirmation-actions"
            style={{ gap: 8 }}
          >
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={mode === "void" ? submitVoid : submitCorrect}
              disabled={busy}
            >
              {busy
                ? "Saving…"
                : mode === "void"
                  ? `Confirm ${ATTENDANCE_VOID_ACTION_LABEL.toLowerCase()}`
                  : "Save correction"}
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={resetPanel}
              disabled={busy}
            >
              Cancel
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

/**
 * Attendance tab — summary roll-up + recent history, with a one-tap "Check in
 * now". The sevadar QR (ID Card tab) deep-links here, so scanning lands on the
 * profile where this button records a session.
 */
function Attendance({
  sevadarId,
  centreId,
  timeZone,
}: {
  sevadarId: string;
  centreId: string;
  timeZone?: string;
}) {
  const { canInCentre } = useCurrentUser();
  const [preset, setPreset] = React.useState<Preset>("all");
  const [customFrom, setCustomFrom] = React.useState("");
  const [customTo, setCustomTo] = React.useState("");
  const { from, to } = presetRange(preset, customFrom, customTo, timeZone);
  // A backwards custom range would ask the API for an empty window; hold the
  // last result instead of flashing "no attendance" while the operator types.
  const invalidRange =
    preset === "custom" && !!from && !!to && from.localeCompare(to) > 0;
  const { data, isLoading } = useAttendance(sevadarId, {
    limit: 100,
    from,
    to,
    enabled: !invalidRange,
  });
  const summary = data?.summary;
  const items = data?.items ?? [];
  const canVoid = canInCentre("attendance.delete", centreId);
  const canCorrect = canInCentre("attendance.write", centreId);

  return (
    <Section
      title="Attendance"
      headingClassName="sevadar-attendance-heading"
      action={
        <div
          className="seg sevadar-attendance-range-controls"
          style={{ fontSize: 12.5 }}
        >
          {PRESETS.map((p) => (
            <button
              key={p.key}
              className={preset === p.key ? "on" : ""}
              onClick={() => setPreset(p.key)}
              style={{ padding: "0 8px" }}
            >
              {p.label}
            </button>
          ))}
        </div>
      }
    >
      {preset === "custom" && (
        <div
          className="row sevadar-attendance-custom-range"
          style={{
            gap: 10,
            flexWrap: "wrap",
            alignItems: "center",
            marginBottom: 18,
          }}
        >
          <span className="faint" style={{ fontSize: 13 }}>
            From
          </span>
          <input
            type="date"
            value={customFrom}
            onChange={(e) => setCustomFrom(e.target.value)}
            style={dateInputStyle}
          />
          <span className="faint" style={{ fontSize: 13 }}>
            To
          </span>
          <input
            type="date"
            value={customTo}
            onChange={(e) => setCustomTo(e.target.value)}
            style={dateInputStyle}
          />
          {invalidRange && (
            <span className="faint" style={{ fontSize: 13 }}>
              From is after To.
            </span>
          )}
        </div>
      )}
      <div
        className="row"
        style={{ gap: 12, flexWrap: "wrap", marginBottom: 18 }}
      >
        <AttStat
          label="Total sessions"
          value={(summary?.total_sessions ?? 0).toLocaleString()}
        />
        <AttStat label="This year" value={summary?.sessions_this_year ?? 0} />
        <AttStat
          label="Last attended"
          value={
            summary?.last_attended
              ? (formatDisplayDate(summary.last_attended, timeZone) ?? "—")
              : "—"
          }
        />
      </div>

      {isLoading ? (
        <div className="card card-pad">
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            Loading attendance…
          </p>
        </div>
      ) : items.length === 0 ? (
        <div className="card card-pad">
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            No attendance recorded for this sevadar yet. Use “Add manual
            attendance” to record a session.
          </p>
        </div>
      ) : (
        <div className="col" style={{ gap: 8 }}>
          {items.map((a) => (
            <AttendanceRow
              key={a.id}
              record={a}
              sevadarId={sevadarId}
              timeZone={timeZone}
              canVoid={canVoid}
              canCorrect={canCorrect}
            />
          ))}
          {data && data.total > items.length && (
            <p className="faint" style={{ fontSize: 12, marginTop: 4 }}>
              Showing the {items.length} most recent of{" "}
              {data.total.toLocaleString()} sessions.
            </p>
          )}
        </div>
      )}
    </Section>
  );
}

function Documents({
  sevadarId,
  centreId,
  missingRequired,
}: {
  sevadarId: string;
  centreId: string | null | undefined;
  missingRequired: string[];
}) {
  const { data: types = [] } = useDocumentTypes(centreId);
  const { data: docs = [], isLoading } = useSevadarDocuments(sevadarId);
  const upload = useUploadSevadarDocument(sevadarId);
  const del = useDeleteSevadarDocument(sevadarId);

  const [documentTypeId, setDocumentTypeId] = React.useState("");
  const [documentDate, setDocumentDate] = React.useState("");
  const [replaceRequest, setReplaceRequest] = React.useState<{
    file: File;
    documentTypeName: string;
    existingFilename: string;
  } | null>(null);
  const [deleteId, setDeleteId] = React.useState<string | null>(null);
  const fileRef = React.useRef<HTMLInputElement>(null);

  async function uploadDocument(file: File) {
    await upload.mutateAsync({
      file,
      documentTypeId,
      documentDate: documentDate || null,
    });
    feedback.success("Document uploaded");
    setDocumentTypeId("");
    setDocumentDate("");
    if (fileRef.current) fileRef.current.value = "";
  }

  function performUpload(file: File) {
    void uploadDocument(file).catch((error: unknown) => {
      feedback.errorFrom(error, {
        title: "Could not upload document",
        description: "Try again.",
      });
    });
  }

  function handleUpload(e: React.FormEvent) {
    e.preventDefault();
    const file = fileRef.current?.files?.[0];
    if (!file) {
      feedback.error("Choose a file first");
      return;
    }
    if (!documentTypeId) {
      feedback.error("Choose a document type");
      return;
    }

    const docType = types.find((t) => t.id === documentTypeId);
    const existing = docs.find((d) => d.document_type_id === documentTypeId);
    if (existing && docType && !docType.allows_multiple) {
      setReplaceRequest({
        file,
        documentTypeName: docType.name,
        existingFilename: existing.original_filename ?? "current file",
      });
      return;
    }

    performUpload(file);
  }

  function handleDelete(id: string) {
    setDeleteId(id);
  }
  async function confirmDelete() {
    if (!deleteId) return;
    await del.mutateAsync(deleteId);
    feedback.success("Document removed");
  }

  return (
    <>
      <Section title="Documents">
        {missingRequired.length > 0 && (
          <div
            className="row"
            style={{
              gap: 8,
              padding: "10px 14px",
              marginBottom: 14,
              borderRadius: 10,
              background: "oklch(0.97 0.03 25)",
              border: "1px solid oklch(0.85 0.08 25)",
              fontSize: 13,
              color: "oklch(0.4 0.15 25)",
            }}
          >
            <Icon
              name="warning"
              style={{ width: 15, height: 15, flexShrink: 0 }}
            />
            Missing required: {missingRequired.join(", ")}
          </div>
        )}

        {types.length === 0 ? (
          <div
            className="card card-pad faint"
            style={{ marginBottom: 16, textAlign: "center" }}
          >
            No document types configured yet. An admin can add some in Settings
            → Document types.
          </div>
        ) : (
          <form
            onSubmit={handleUpload}
            className="card card-pad"
            style={{ marginBottom: 16 }}
          >
            <div
              className="row"
              style={{ gap: 12, flexWrap: "wrap", alignItems: "flex-end" }}
            >
              <Field label="Document type">
                <select
                  style={inputStyle}
                  value={documentTypeId}
                  onChange={(e) => setDocumentTypeId(e.target.value)}
                >
                  <option value="">Choose…</option>
                  {types.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                      {t.is_required ? " (required)" : ""}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Document Date">
                <input
                  type="date"
                  style={inputStyle}
                  value={documentDate}
                  onChange={(e) => setDocumentDate(e.target.value)}
                />
              </Field>
              <Field label="File">
                <input
                  ref={fileRef}
                  type="file"
                  accept=".pdf,.doc,.docx,.jpg,.jpeg,.png"
                  style={inputStyle}
                />
              </Field>
              <button
                className="btn btn-primary"
                type="submit"
                disabled={upload.isPending}
              >
                {upload.isPending ? "Uploading…" : "Upload"}
              </button>
            </div>
          </form>
        )}

        {isLoading && <p className="faint">Loading…</p>}
        {!isLoading && docs.length === 0 && (
          <p className="faint">No documents uploaded yet.</p>
        )}
        {docs.map((d) => (
          <div
            key={d.id}
            className="row"
            style={{
              justifyContent: "space-between",
              padding: "11px 14px",
              border: "1px solid var(--line)",
              borderRadius: 10,
              marginBottom: 8,
              background: "var(--surface-2)",
            }}
          >
            <div>
              <div style={{ fontWeight: 700, fontSize: 13.5 }}>
                {d.document_type_name}
              </div>
              <div className="faint" style={{ fontSize: 12 }}>
                {d.original_filename}
                {d.document_date
                  ? ` · ${formatDisplayDate(d.document_date) ?? "—"}`
                  : ""}
              </div>
            </div>
            <div className="row" style={{ gap: 8 }}>
              <a
                className="btn btn-ghost btn-sm"
                href={fileUrl(`/api/v1/files/${d.file_id}`)}
                target="_blank"
                rel="noreferrer"
              >
                <Icon name="download" /> Download
              </a>
              <button
                className="btn btn-ghost btn-sm"
                onClick={() => handleDelete(d.id)}
              >
                <Icon name="x" /> Remove
              </button>
            </div>
          </div>
        ))}
      </Section>
      <ConfirmDialog
        open={replaceRequest !== null}
        onOpenChange={(nextOpen) => {
          if (!nextOpen) setReplaceRequest(null);
        }}
        title="Replace existing document?"
        description={
          replaceRequest
            ? `${replaceRequest.documentTypeName} already has ${replaceRequest.existingFilename} on file.`
            : "The existing document will be archived."
        }
        consequences={[
          "The previous file is archived, not deleted.",
          "The new upload becomes the current document.",
        ]}
        confirmLabel="Replace document"
        destructive
        pending={upload.isPending}
        onConfirm={() =>
          replaceRequest
            ? uploadDocument(replaceRequest.file)
            : Promise.resolve()
        }
      />
      <ConfirmDialog
        open={deleteId !== null}
        onOpenChange={(nextOpen) => {
          if (!nextOpen) setDeleteId(null);
        }}
        title="Remove this document?"
        description="The document will no longer be attached to this profile."
        confirmLabel="Remove document"
        destructive
        pending={del.isPending}
        onConfirm={confirmDelete}
      />
    </>
  );
}

function IdCardPanel({
  s,
  name,
  centreName,
}: {
  s: SevadarDetail;
  name: string;
  centreName: string;
}) {
  const regenerate = useResetQrCode(s.id);
  const revert = useUndoQrReset(s.id);
  const { can } = useCurrentUser();
  const canReadCards = can("id_cards.read");
  const canWriteCards = can("id_cards.write");
  const {
    data: historyCards,
    isLoading: cardLoading,
    isError: cardError,
  } = useAllIdCards({ sevadarId: s.id }, canReadCards);
  const cards = historyCards ?? [];
  const live =
    cards.find((card) =>
      ["DRAFT", "PRINTED", "ACTIVE", "DAMAGED"].includes(card.status),
    ) ?? null;
  const [expandedHistoryId, setExpandedHistoryId] = React.useState<
    string | null
  >(null);
  const selectedHistoryId = cards.some((card) => card.id === expandedHistoryId)
    ? expandedHistoryId
    : null;
  const {
    data: selectedCardDetail,
    isLoading: historyEventsLoading,
    isError: historyEventsError,
  } = useIdCard(selectedHistoryId, canReadCards);
  const issue = useIssueIdCard();
  const [regenerateConfirmOpen, setRegenerateConfirmOpen] =
    React.useState(false);

  function handleRegenerate() {
    setRegenerateConfirmOpen(true);
  }

  async function confirmRegenerate() {
    try {
      await withTotpStepUp(() =>
        regenerate.mutateAsync({ reason_code: "OTHER" }),
      );
      feedback.success("New QR code generated");
    } catch (error) {
      throw error;
    }
  }

  async function handleRevert() {
    try {
      await withTotpStepUp(() =>
        revert.mutateAsync({ confirm_cancel_printed: false }),
      );
      feedback.success("Reverted to the previous QR code");
    } catch (error) {
      feedback.errorFrom(error, {
        title: "Could not revert QR code",
        description: "Try again.",
      });
    }
  }

  function handleIssue() {
    issue.mutate(
      { sevadar_id: s.id },
      {
        onSuccess: () => feedback.success("ID card issued into the register"),
        onError: () =>
          feedback.error(
            "Could not issue ID card (live card may already exist)",
          ),
      },
    );
  }

  const statusLabel = live
    ? live.status
    : canReadCards
      ? cardLoading
        ? "…"
        : cardError
          ? "Unavailable"
          : "No card"
      : "—";
  const badgeKind = live?.status === "ACTIVE" ? "ok" : live ? "indigo" : "gray";

  return (
    <div className="sevadar-profile-grid">
      <Section title="ID Card">
        <div
          style={{
            borderRadius: 16,
            overflow: "hidden",
            boxShadow: "var(--shadow)",
            background: "oklch(0.32 0.035 262)",
            color: "white",
          }}
        >
          <div
            style={{
              padding: "16px 18px",
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
            }}
          >
            <div>
              <div style={{ fontWeight: 800, fontSize: 15 }}>SIMS</div>
              <div style={{ fontSize: 10.5, color: "oklch(0.75 0.03 262)" }}>
                RSSB Australia · Sevadar
              </div>
            </div>
            <Badge kind={badgeKind}>
              <Icon name="id" /> {statusLabel}
            </Badge>
          </div>
          <div className="row" style={{ gap: 14, padding: "6px 18px 20px" }}>
            <Avatar
              name={name}
              size={62}
              square
              src={fileUrl(s.photo_url)}
              tone="brand"
            />
            <div>
              <div style={{ fontWeight: 800, fontSize: 17 }}>{name}</div>
              <div
                style={{
                  fontSize: 12,
                  color: "oklch(0.8 0.02 262)",
                  marginTop: 3,
                }}
              >
                {live?.card_id ??
                  displayReference(s.human_ref, s.simsv1_sevadar_id)}
              </div>
              {s.card_id && (
                <div style={{ fontSize: 12, color: "oklch(0.8 0.02 262)" }}>
                  SIMS v1 card ID: {s.card_id}
                </div>
              )}
              <div style={{ fontSize: 12, color: "oklch(0.8 0.02 262)" }}>
                {centreName} · {s.current_seva?.category ?? "Sevadar"}
              </div>
            </div>
          </div>
        </div>
        <div
          className="row"
          style={{ gap: 8, marginTop: 12, flexWrap: "wrap" }}
        >
          {live && canReadCards && (
            <Link
              className="btn btn-ghost btn-sm"
              href={`/id-cards/${live.id}`}
            >
              Open register entry
            </Link>
          )}
          {!live && canWriteCards && (
            <button
              className="btn btn-primary btn-sm"
              type="button"
              onClick={handleIssue}
              disabled={issue.isPending || cardLoading || cardError}
            >
              {issue.isPending ? "Issuing…" : "Issue ID card"}
            </button>
          )}
          {canReadCards && (
            <Link className="btn btn-ghost btn-sm" href="/id-cards">
              All ID cards
            </Link>
          )}
        </div>
        <div
          className="row"
          style={{ gap: 8, marginTop: 12, flexWrap: "wrap" }}
        >
          <button
            className="btn btn-ghost btn-sm"
            onClick={handleRegenerate}
            disabled={regenerate.isPending}
          >
            <Icon name="rotation" />{" "}
            {regenerate.isPending ? "Generating…" : "Regenerate QR"}
          </button>
          {s.has_previous_qr_code && (
            <button
              className="btn btn-ghost btn-sm"
              onClick={handleRevert}
              disabled={revert.isPending}
            >
              {revert.isPending ? "Reverting…" : "Revert QR"}
            </button>
          )}
        </div>
      </Section>
      {canReadCards && (
        <Section title="Card history">
          {cardLoading && <p className="faint">Loading ID-card history…</p>}
          {cardError && (
            <p style={{ color: "var(--discont)" }}>
              Could not load ID-card history.
            </p>
          )}
          {!cardLoading && !cardError && cards.length === 0 && (
            <p className="faint">No ID-card history recorded.</p>
          )}
          {cards.length > 0 && (
            <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
              {cards.map((card, index) => {
                const showEvents = selectedHistoryId === card.id;
                const events =
                  selectedCardDetail?.id === card.id
                    ? selectedCardDetail.events
                    : [];
                return (
                  <li
                    key={card.id}
                    style={{
                      padding: "10px 0",
                      borderBottom:
                        index === cards.length - 1
                          ? "none"
                          : "1px solid var(--line-soft)",
                    }}
                  >
                    <div
                      className="row"
                      style={{
                        justifyContent: "space-between",
                        gap: 10,
                        flexWrap: "wrap",
                      }}
                    >
                      <div>
                        <strong>{card.card_id}</strong>
                        <span className="faint" style={{ fontSize: 12 }}>
                          {" "}
                          · {card.status} · Issued{" "}
                          {formatDisplayDate(card.issued_at.slice(0, 10)) ??
                            "—"}
                        </span>
                      </div>
                      <div className="row" style={{ gap: 6 }}>
                        <button
                          className="btn btn-ghost btn-sm"
                          type="button"
                          aria-expanded={showEvents}
                          aria-controls={`id-card-events-${card.id}`}
                          onClick={() =>
                            setExpandedHistoryId((previous) =>
                              previous === card.id ? null : card.id,
                            )
                          }
                        >
                          {showEvents ? "Hide events" : "Show events"}
                        </button>
                        <Link
                          className="btn btn-ghost btn-sm"
                          href={`/id-cards/${card.id}`}
                        >
                          Register entry
                        </Link>
                      </div>
                    </div>
                    {showEvents && (
                      <div
                        id={`id-card-events-${card.id}`}
                        style={{ marginTop: 8 }}
                      >
                        {historyEventsLoading && (
                          <p className="faint">Loading card events…</p>
                        )}
                        {historyEventsError && (
                          <p style={{ color: "var(--discont)" }}>
                            Could not load card events.
                          </p>
                        )}
                        {!historyEventsLoading &&
                          !historyEventsError &&
                          events.length === 0 && (
                            <p className="faint">No events recorded.</p>
                          )}
                        {events.length > 0 && (
                          <ul
                            style={{
                              listStyle: "none",
                              padding: 0,
                              margin: 0,
                            }}
                          >
                            {events.map((event, eventIndex) => (
                              <li
                                key={event.id}
                                style={{
                                  padding: "8px 0",
                                  borderBottom:
                                    eventIndex === events.length - 1
                                      ? "none"
                                      : "1px solid var(--line-soft)",
                                  fontSize: 13,
                                }}
                              >
                                <strong>{event.event_type}</strong>
                                <span className="faint">
                                  {" "}
                                  ·{" "}
                                  {formatDisplayDate(
                                    event.occurred_at.slice(0, 10),
                                  ) ?? "—"}{" "}
                                  · {event.source}
                                </span>
                                {event.reason && (
                                  <div
                                    className="faint"
                                    style={{ fontSize: 11.5, marginTop: 2 }}
                                  >
                                    {event.reason}
                                  </div>
                                )}
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </Section>
      )}
      <ConfirmDialog
        open={regenerateConfirmOpen}
        onOpenChange={setRegenerateConfirmOpen}
        title="Generate a new QR code?"
        description="The old QR code will stop working. You can revert once."
        confirmLabel="Generate QR code"
        destructive
        pending={regenerate.isPending}
        onConfirm={confirmRegenerate}
      />
    </div>
  );
}
