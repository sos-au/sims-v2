"use client";

/**
 * Sevadar profile — FULL PAGE (not a drawer), faithful port of the prototype's
 * Profile. Fetches the enriched sevadar detail by id — including emergency
 * contacts, certs, languages and availability. The ID & QR tab renders the
 * sevadar's real check-in QR token (qrcode.react), with regenerate/revert
 * controls backed by app.api.routes.sevadars' qr-code endpoints.
 */
import * as React from "react";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { QRCodeCanvas } from "qrcode.react";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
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
import {
  useRegenerateQrCode,
  useRevertQrCode,
  useSevadar,
  useUploadMemberPhoto,
} from "@/lib/people-api";
import {
  useDeleteSevadarDocument,
  useDocumentTypes,
  useSevadarDocuments,
  useUploadSevadarDocument,
} from "@/lib/sevadar-documents-api";
import { useSevaList } from "@/lib/seva-api";
import {
  useAttendance,
  useAttendanceToday,
  useCheckoutAttendance,
  useRecordAttendance,
} from "@/lib/attendance-api";
import { SevaDialog } from "@/components/sevadars/seva-dialog";
import { FinishSevaDialog } from "@/components/sevadars/finish-seva-dialog";
import type {
  AttendanceRecord,
  CertItem,
  CertStatus,
  EmergencyContact,
  SevadarDetail,
  SevaHistoryItem,
  SevaRecord,
} from "@/lib/api-types";

const TABS = [
  "Overview",
  "Certs & Languages",
  "Availability",
  "Seva history",
  "Attendance",
  "Documents",
  "ID & QR",
] as const;
type Tab = (typeof TABS)[number];

const STATUS_LABEL: Record<string, string> = {
  ACTIVE: "Active",
  ON_LEAVE: "On Leave",
  INACTIVE: "Inactive",
};

function statusBadge(s: string) {
  const label = STATUS_LABEL[s] ?? s;
  if (s === "ACTIVE")
    return (
      <Badge kind="gray" dot="var(--indigo)">
        {label}
      </Badge>
    );
  if (s === "ON_LEAVE")
    return (
      <Badge kind="gray" dot="var(--warn)">
        {label}
      </Badge>
    );
  return (
    <Badge kind="gray" dot="var(--ink-faint)">
      {label}
    </Badge>
  );
}

/** Build + download a Sevadar Profile PDF (client-side), matching the SIMS sheet. */
async function exportSevadarPdf(s: SevadarDetail) {
  const { jsPDF } = await import("jspdf");
  const doc = new jsPDF({ unit: "pt", format: "a4" });
  const W = doc.internal.pageSize.getWidth();
  const H = doc.internal.pageSize.getHeight();
  const M = 44;
  const name = fullName(s.first_name, s.last_name) || "Sevadar";
  let y = 56;

  const ensure = (need: number) => {
    if (y + need > H - 48) {
      doc.addPage();
      y = 54;
    }
  };
  const fmt = (iso: string | null) =>
    iso
      ? new Date(iso).toLocaleDateString("en-AU", {
          day: "numeric",
          month: "long",
          year: "numeric",
        })
      : "";
  const ROLE_LABEL: Record<string, string> = {
    SEVADAR: "Sevadar",
    LEAD: "Head Sevadar",
    ASSISTANT_COORDINATOR: "Second Incharge",
    COORDINATOR: "Coordinator",
  };
  const team = (h: SevaHistoryItem) =>
    [h.category, h.area].filter(Boolean).join(" - ") || "—";
  const phone = (p: string | null) => {
    const d = (p ?? "").replace(/\D/g, "");
    return d.length === 10
      ? `${d.slice(0, 4)} ${d.slice(4, 7)} ${d.slice(7)}`
      : p || "—";
  };
  const STATE: Record<string, string> = {
    VIC: "Victoria",
    NSW: "New South Wales",
    QLD: "Queensland",
    SA: "South Australia",
    WA: "Western Australia",
    TAS: "Tasmania",
    NT: "Northern Territory",
    ACT: "Australian Capital Territory",
  };

  // Title + rule
  doc.setFont("helvetica", "bold");
  doc.setFontSize(17);
  doc.setTextColor(20, 20, 20);
  doc.text(`${name} - Sevadar Profile`, M, y);
  y += 9;
  doc.setDrawColor(31, 56, 100);
  doc.setLineWidth(1.4);
  doc.line(M, y, W - M, y);
  doc.setLineWidth(0.5);
  y += 26;

  const section = (t: string) => {
    ensure(34);
    doc.setFillColor(31, 56, 100);
    doc.circle(M + 4, y - 3.5, 2.6, "F");
    doc.setFont("helvetica", "bold");
    doc.setFontSize(13);
    doc.setTextColor(31, 56, 100);
    doc.text(t, M + 14, y);
    y += 19;
  };
  const kv = (k: string, v: string) => {
    const lines = doc.splitTextToSize(v || "—", W - 2 * M - 195) as string[];
    ensure(15 * lines.length + 3);
    doc.setFont("helvetica", "bold");
    doc.setFontSize(10);
    doc.setTextColor(95, 95, 95);
    doc.text(k, M + 4, y);
    doc.setFont("helvetica", "normal");
    doc.setTextColor(25, 25, 25);
    doc.text(lines, M + 195, y);
    y += 15 * lines.length + 3;
  };

  const age = s.birth_year ? new Date().getFullYear() - s.birth_year : null;
  const ec =
    (s.emergency_contacts ?? []).find((c) => c.is_primary) ??
    (s.emergency_contacts ?? [])[0];

  section("Personal Information");
  kv("Contact Number:", phone(s.mobile));
  kv("Email:", s.email ?? "—");
  kv(
    "Suburb:",
    [s.suburb, s.state ? (STATE[s.state] ?? s.state) : null]
      .filter(Boolean)
      .join(" - ") || "—",
  );
  kv("Centre:", s.centre_name ?? "—");
  kv("Age:", age != null ? String(age) : "—");
  kv("Languages:", (s.languages ?? []).join(", ") || "—");
  kv(
    "Emergency Contact:",
    ec ? `${ec.name}${ec.phone ? " - " + phone(ec.phone) : ""}` : "—",
  );
  y += 12;

  section("Work Experience");
  kv("Occupation:", s.current_occupation ?? "—");
  kv("Relevant Work Experience (Yrs):", "None");
  kv(
    "Certificates:",
    (s.certificates ?? []).map((c) => c.name).join(", ") || "—",
  );
  y += 12;

  section("Seva History");
  const COLS = [
    { x: M + 4, w: 205, label: "Assigned team" },
    { x: M + 213, w: 88, label: "Role" },
    { x: M + 305, w: 98, label: "Start date" },
    { x: M + 405, w: 100, label: "End date" },
  ];
  const table = (title: string, rows: SevaHistoryItem[]) => {
    ensure(46);
    doc.setFont("helvetica", "bold");
    doc.setFontSize(10.5);
    doc.setTextColor(31, 56, 100);
    doc.text(title, M + 4, y);
    y += 15;
    doc.setFont("helvetica", "bold");
    doc.setFontSize(9);
    doc.setTextColor(110, 110, 110);
    COLS.forEach((c) => doc.text(c.label, c.x, y));
    y += 5;
    doc.setDrawColor(205, 205, 205);
    doc.line(M + 4, y, W - M, y);
    y += 12;
    doc.setFont("helvetica", "normal");
    doc.setFontSize(9.5);
    if (rows.length === 0) {
      doc.setTextColor(150, 150, 150);
      doc.text("None", M + 4, y);
      y += 16;
      return;
    }
    const sorted = [...rows].sort((a, b) =>
      (a.start_date ?? "").localeCompare(b.start_date ?? ""),
    );
    for (const h of sorted) {
      const cells = [
        team(h),
        ROLE_LABEL[h.role ?? ""] ?? h.role ?? "—",
        fmt(h.start_date),
        h.end_date ? fmt(h.end_date) : "till date",
      ];
      const wrapped = cells.map(
        (t, i) => doc.splitTextToSize(t, COLS[i].w) as string[],
      );
      const lineN = Math.max(...wrapped.map((w2) => w2.length));
      ensure(lineN * 12 + 6);
      doc.setTextColor(30, 30, 30);
      wrapped.forEach((w2, i) => doc.text(w2, COLS[i].x, y));
      y += lineN * 12 + 5;
    }
    y += 10;
  };
  const hist = s.seva_history ?? [];
  table(
    "Current seva",
    hist.filter((h) => h.status === "ACTIVE"),
  );
  table(
    "Previous seva",
    hist.filter((h) => h.status !== "ACTIVE"),
  );

  const now = new Date();
  const fdate = now.toLocaleDateString("en-AU", {
    day: "numeric",
    month: "long",
    year: "numeric",
  });
  const ftime = now.toLocaleTimeString("en-AU", {
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  });
  doc.setFont("helvetica", "italic");
  doc.setFontSize(8.5);
  doc.setTextColor(150, 150, 150);
  doc.text(
    `This document is auto generated from SIMS on ${fdate}, ${ftime}.`,
    M,
    H - 30,
  );

  doc.save(`${name}_ ${(s.mobile ?? "").replace(/\s+/g, "")}.pdf`);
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
        onSuccess: () => toast.success("Checked out"),
        onError: () => toast.error("Could not check out"),
      });
    else
      checkIn.mutate(
        { source: "MANUAL" },
        {
          onSuccess: () => toast.success("Checked in"),
          onError: (e: unknown) =>
            toast.error(
              (e as { response?: { status?: number } })?.response?.status ===
                409
                ? "Already checked in — check out first"
                : "Could not check in",
            ),
        },
      );
  };

  return (
    <button
      className="btn btn-sm"
      onClick={act}
      disabled={busy}
      style={{
        color: "white",
        background: checkedIn ? "oklch(0.58 0.14 55)" : "oklch(0.5 0.13 155)",
      }}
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
  const { data: s, isLoading, isError } = useSevadar(params.sevadarId);
  const [tab, setTab] = React.useState<Tab>("Overview");

  // Context-aware back link: pages that link here (e.g. the waitlist detail) can
  // pass ?from=<path>&fromLabel=<text> so "back" returns where the user came from.
  // Only internal paths are honoured (guards against open-redirect via the param).
  const search = useSearchParams();
  const fromParam = search.get("from");
  const safeFrom =
    fromParam && fromParam.startsWith("/") && !fromParam.startsWith("//")
      ? fromParam
      : null;
  const backHref = safeFrom ?? "/sevadars";
  const backLabel = safeFrom
    ? search.get("fromLabel") || "Back"
    : "All sevadars";

  // Profile photo upload (lives on the member; '' until the sevadar loads — the
  // upload control only renders once `s` exists, so it never fires with an empty id).
  const photoInput = React.useRef<HTMLInputElement>(null);
  const uploadPhoto = useUploadMemberPhoto(s?.member_id ?? "");
  const onPhotoPick = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    if (!/^image\/(jpe?g|png|webp)$/.test(f.type)) {
      toast.error("Please choose a JPEG, PNG, or WEBP image.");
      return;
    }
    if (f.size > 25 * 1024 * 1024) {
      toast.error("Image is too large (max 25 MB).");
      return;
    }
    uploadPhoto.mutate(f, {
      onSuccess: () => toast.success("Photo updated"),
      onError: () => toast.error("Could not upload photo"),
    });
  };

  if (!s) {
    return (
      <div className="page page-wide fade-in">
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

  const centreName = s.centre_name ?? "";
  const name = fullName(s.first_name, s.last_name);
  const since = s.seva_continuous_start_date
    ? new Date(s.seva_continuous_start_date).getFullYear()
    : null;

  return (
    <div className="page page-wide fade-in">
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
      <div className="card" style={{ overflow: "hidden", marginBottom: 20 }}>
        <div
          style={{
            background: "oklch(0.32 0.035 274)",
            color: "white",
            padding: "24px 28px 0",
          }}
        >
          <div
            className="row"
            style={{ gap: 18, paddingBottom: 20, alignItems: "flex-start" }}
          >
            <button
              type="button"
              onClick={() => photoInput.current?.click()}
              title="Change photo"
              aria-label={`Change photo for ${name}`}
              disabled={uploadPhoto.isPending}
              style={{
                position: "relative",
                border: "none",
                padding: 0,
                background: "none",
                cursor: "pointer",
                borderRadius: 14,
                flexShrink: 0,
              }}
            >
              <Avatar name={name} size={84} square src={fileUrl(s.photo_url)} />
              <span
                aria-hidden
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
                }}
              >
                <Icon name="upload" style={{ width: 13, height: 13 }} />
              </span>
              <input
                ref={photoInput}
                type="file"
                accept="image/jpeg,image/png,image/webp"
                style={{ display: "none" }}
                onChange={onPhotoPick}
              />
            </button>
            <div className="grow" style={{ flex: 1 }}>
              <div className="row" style={{ gap: 10 }}>
                <h1
                  style={{
                    fontSize: 26,
                    fontWeight: 800,
                    margin: 0,
                    letterSpacing: "-0.4px",
                  }}
                >
                  {name}
                </h1>
                <GenderTag g={s.gender} />
              </div>
              <div
                className="row"
                style={{
                  gap: 14,
                  marginTop: 8,
                  fontSize: 13,
                  color: "oklch(0.82 0.02 274)",
                  flexWrap: "wrap",
                }}
              >
                <span>{s.id.slice(0, 8)}</span>
                {s.legacy_sevadar_id != null && (
                  <>
                    <span>·</span>
                    <span title="Old sevadar ID">#{s.legacy_sevadar_id}</span>
                  </>
                )}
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
              </div>
            </div>
            <div className="row" style={{ gap: 8 }}>
              <button
                className="btn btn-sm"
                onClick={() => exportSevadarPdf(s)}
                style={{ color: "white", background: "oklch(0.42 0.05 274)" }}
              >
                <Icon name="download" style={{ width: 15, height: 15 }} /> PDF
              </button>
              <CheckInButton sevadarId={s.id} />
              <Link
                className="btn btn-sm"
                href={`/sevadars/${s.id}/edit`}
                style={{ color: "white", background: "oklch(0.42 0.05 274)" }}
              >
                <Icon name="edit" style={{ width: 15, height: 15 }} /> Edit
              </Link>
            </div>
          </div>
          <div className="tabs" style={{ borderBottom: "none" }}>
            {TABS.map((t) => (
              <button
                key={t}
                onClick={() => setTab(t)}
                className="tab"
                style={{
                  color: tab === t ? "white" : "oklch(0.72 0.03 274)",
                  borderBottomColor:
                    tab === t ? "oklch(0.7 0.1 274)" : "transparent",
                }}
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
        {tab === "Overview" && <Overview s={s} centreName={centreName} />}
        {tab === "Certs & Languages" && (
          <CertsLangs
            languages={s.languages ?? []}
            certificates={s.certificates ?? []}
          />
        )}
        {tab === "Availability" && (
          <Availability availability={s.availability} />
        )}
        {tab === "Seva history" && <SevaHistory sevadarId={s.id} />}
        {tab === "Attendance" && <Attendance sevadarId={s.id} />}
        {tab === "Documents" && (
          <Documents
            sevadarId={s.id}
            centreId={s.centre_id}
            missingRequired={s.missing_required_documents ?? []}
          />
        )}
        {tab === "ID & QR" && (
          <IdQr s={s} name={name} centreName={centreName} />
        )}
      </div>
    </div>
  );
}

function Section({
  title,
  children,
  action,
}: {
  title: string;
  children: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <div style={{ marginBottom: 22 }}>
      <div
        className="row"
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
      className="row"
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

function yesNo(v: boolean) {
  return <Badge kind={v ? "ok" : "gray"}>{v ? "Yes" : "No"}</Badge>;
}

function Overview({ s, centreName }: { s: SevadarDetail; centreName: string }) {
  const age = s.birth_year ? new Date().getFullYear() - s.birth_year : null;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 28 }}>
      <div>
        <Section title="Personal details">
          <Row
            label="Full name"
            value={fullName(s.first_name, s.last_name)}
            icon="user"
          />
          <Row label="Title" value={s.title ?? "—"} />
          <Row label="Middle name" value={s.middle_name ?? "—"} />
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
          <Row label="Contact preference" value={s.contact_preference ?? "—"} />
          <Row label="Member comments" value={s.comments ?? "—"} />
          <Row label="Suburb" value={s.suburb ?? "—"} icon="mapPin" />
          <Row label="Centre" value={centreName || "—"} icon="mapPin" />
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
            label="Initiated"
            value={
              s.is_initiated
                ? s.year_initiated
                  ? `Yes · ${s.year_initiated}`
                  : "Yes"
                : "No"
            }
          />
          <Row
            label="Induction completed"
            value={
              s.induction_completed
                ? s.induction_completed_at
                  ? `Yes · ${s.induction_completed_at}`
                  : "Yes"
                : "No"
            }
          />
          <Row label="Verified" value={yesNo(s.verified)} />
        </Section>

        <div style={{ marginTop: 22 }}>
          <Section title="Sangat membership">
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
                  <div style={{ fontWeight: 700, fontSize: 13.5 }}>
                    Member of the sangat
                  </div>
                  <div className="faint" style={{ fontSize: 12 }}>
                    Member ID {s.member_id.slice(0, 8)}
                  </div>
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
                  {c.phone && (
                    <a
                      className="btn btn-ghost btn-sm"
                      href={`tel:${c.phone}`}
                      title={`Call ${c.name}`}
                      style={{ flexShrink: 0 }}
                    >
                      <Icon name="phone" style={{ width: 15, height: 15 }} />
                    </a>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Section>
  );
}

const CERT_BADGE: Record<
  CertStatus,
  { kind: "ok" | "warn" | "danger" | "gray"; label: string }
> = {
  VALID: { kind: "ok", label: "Valid" },
  EXPIRING: { kind: "warn", label: "Expiring" },
  EXPIRED: { kind: "danger", label: "Expired" },
  NONE: { kind: "gray", label: "No expiry" },
};

function fmtDate(iso: string | null) {
  if (!iso) return null;
  const d = new Date(iso);
  return d.toLocaleDateString("en-AU", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

function CertsLangs({
  languages,
  certificates,
}: {
  languages: string[];
  certificates: CertItem[];
}) {
  return (
    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 28 }}>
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

      <Section title="Certificates & licences">
        {certificates.length === 0 ? (
          <div className="card card-pad">
            <p className="faint" style={{ fontSize: 13, margin: 0 }}>
              No certificates recorded for this sevadar.
            </p>
          </div>
        ) : (
          <div className="col" style={{ gap: 10 }}>
            {certificates.map((c, i) => {
              const badge = CERT_BADGE[c.status];
              const expiry = fmtDate(c.expiry_date);
              return (
                <div
                  key={c.name + i}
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
                      </div>
                    </div>
                    <Badge kind={badge.kind}>{badge.label}</Badge>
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

const WEEKDAYS: { code: string; label: string }[] = [
  { code: "MON", label: "Monday" },
  { code: "TUE", label: "Tuesday" },
  { code: "WED", label: "Wednesday" },
  { code: "THU", label: "Thursday" },
  { code: "FRI", label: "Friday" },
  { code: "SAT", label: "Saturday" },
  { code: "SUN", label: "Sunday" },
];

function Availability({ availability }: { availability: string[] }) {
  const set = new Set(availability);
  return (
    <Section title="Weekly availability">
      {availability.length === 0 ? (
        <div className="card card-pad">
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            No availability has been recorded for this sevadar.
          </p>
        </div>
      ) : (
        <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
          {WEEKDAYS.map((d) => {
            const on = set.has(d.code);
            return (
              <div
                key={d.code}
                className="col"
                style={{
                  alignItems: "center",
                  gap: 8,
                  padding: "14px 18px",
                  minWidth: 92,
                  borderRadius: 12,
                  border:
                    "1px solid " + (on ? "var(--indigo-tint)" : "var(--line)"),
                  background: on ? "var(--indigo-tint2)" : "var(--surface)",
                }}
              >
                <span
                  style={{
                    display: "inline-grid",
                    placeItems: "center",
                    width: 30,
                    height: 30,
                    borderRadius: 9,
                    background: on ? "var(--indigo)" : "var(--paper-2)",
                    color: on ? "white" : "var(--line-strong)",
                  }}
                >
                  <Icon
                    name={on ? "check" : "x"}
                    style={{ width: 17, height: 17 }}
                  />
                </span>
                <span
                  style={{
                    fontSize: 12.5,
                    fontWeight: 700,
                    color: on ? "var(--ink)" : "var(--ink-faint)",
                  }}
                >
                  {d.label}
                </span>
              </div>
            );
          })}
        </div>
      )}
      <p className="faint" style={{ fontSize: 12.5, marginTop: 12 }}>
        Recorded at the day level. Wednesday availability is used by the
        rotation and waitlist modules to confirm mid-week seva.
      </p>
    </Section>
  );
}

function fmtFullDate(iso: string | null): string | null {
  if (!iso) return null;
  return new Date(iso).toLocaleDateString("en-AU", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

function dateRange(h: SevaRecord): string {
  const start = fmtFullDate(h.start_date) ?? "—";
  const end =
    fmtFullDate(h.end_date) ?? (h.status === "ACTIVE" ? "present" : "—");
  return `${start} – ${end}`;
}

function durationLabel(from: Date, to: Date): string {
  let months =
    (to.getFullYear() - from.getFullYear()) * 12 +
    (to.getMonth() - from.getMonth());
  if (to.getDate() < from.getDate()) months -= 1;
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
): Map<SevaRecord, { from: Date; to: Date }> {
  const dated = history.filter((h) => h.start_date);
  const asc = [...dated].sort(
    (a, b) =>
      new Date(a.start_date!).getTime() - new Date(b.start_date!).getTime(),
  );
  const now = new Date();
  const gaps = new Map<SevaRecord, { from: Date; to: Date }>();
  let coverageEnd: Date | null = null;
  for (const e of asc) {
    const start = new Date(e.start_date!);
    const end = e.end_date ? new Date(e.end_date) : now;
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
function SevaHistory({ sevadarId }: { sevadarId: string }) {
  const { data: list, isLoading } = useSevaList(sevadarId);
  const [addOpen, setAddOpen] = React.useState(false);
  const [editSeva, setEditSeva] = React.useState<SevaRecord | null>(null);
  const [finishSeva, setFinishSeva] = React.useState<SevaRecord | null>(null);

  const history = list ?? [];
  const gaps = computeGaps(history);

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
      />
      <SevaDialog
        open={!!editSeva}
        onOpenChange={(v) => !v && setEditSeva(null)}
        sevadarId={sevadarId}
        seva={editSeva}
      />
      <FinishSevaDialog
        open={!!finishSeva}
        onOpenChange={(v) => !v && setFinishSeva(null)}
        sevadarId={sevadarId}
        seva={finishSeva}
      />
    </Section>
  );
}

function fmtTimeOnly(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleTimeString("en-AU", {
    hour: "2-digit",
    minute: "2-digit",
  });
}

function fmtDuration(min: number | null): string | null {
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

/** Record attendance for a chosen past date (date picker + Add). */
function AddByDate({ sevadarId }: { sevadarId: string }) {
  const record = useRecordAttendance(sevadarId);
  const [d, setD] = React.useState("");
  const today = new Date().toISOString().slice(0, 10);
  const add = () => {
    if (!d) return;
    record.mutate(
      { source: "MANUAL", start_time: `${d}T12:00:00` },
      {
        onSuccess: () => {
          toast.success("Attendance added");
          setD("");
        },
        onError: (e: unknown) =>
          toast.error(
            (e as { response?: { status?: number } })?.response?.status === 409
              ? "Already recorded for that day"
              : "Could not add attendance",
          ),
      },
    );
  };
  return (
    <div className="row" style={{ gap: 6 }}>
      <input
        type="date"
        value={d}
        max={today}
        onChange={(e) => setD(e.target.value)}
        style={{
          height: 30,
          padding: "0 8px",
          borderRadius: 8,
          border: "1px solid var(--line)",
          background: "var(--surface)",
          fontSize: 12.5,
          color: "var(--ink)",
        }}
      />
      <button
        className="btn btn-ghost btn-sm"
        onClick={add}
        disabled={!d || record.isPending}
      >
        <Icon name="plus" style={{ width: 14, height: 14 }} /> Add date
      </button>
    </div>
  );
}

/**
 * Attendance tab — summary roll-up + recent history, with a one-tap "Check in
 * now". The sevadar QR (ID & QR tab) deep-links here, so scanning lands on the
 * profile where this button records a session.
 */
function Attendance({ sevadarId }: { sevadarId: string }) {
  const { data, isLoading } = useAttendance(sevadarId, { limit: 100 });
  const summary = data?.summary;
  const items = data?.items ?? [];

  return (
    <Section
      title="Attendance"
      action={
        <div className="row" style={{ gap: 8 }}>
          <AddByDate sevadarId={sevadarId} />
          <CheckInButton sevadarId={sevadarId} />
        </div>
      }
    >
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
            summary?.last_attended ? fmtFullDate(summary.last_attended) : "—"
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
            No attendance recorded for this sevadar yet. Use “Check in now” to
            record a session.
          </p>
        </div>
      ) : (
        <div className="col" style={{ gap: 8 }}>
          {items.map((a) => {
            const badge = ATT_BADGE[a.source];
            const dur = fmtDuration(a.duration_minutes);
            return (
              <div
                key={a.id}
                className="card card-pad"
                style={{ padding: "10px 14px" }}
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
                      {fmtFullDate(a.start_time) ?? "—"}
                    </div>
                    <div
                      className="faint"
                      style={{ fontSize: 12, marginTop: 2 }}
                    >
                      {fmtTimeOnly(a.start_time)}
                      {a.end_time ? ` – ${fmtTimeOnly(a.end_time)}` : ""}
                      {dur ? ` · ${dur}` : ""}
                      {a.seva_area ? ` · ${a.seva_area}` : ""}
                    </div>
                  </div>
                  <Badge kind={badge.kind}>{badge.label}</Badge>
                </div>
              </div>
            );
          })}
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
  centreId: string;
  missingRequired: string[];
}) {
  const { data: types = [] } = useDocumentTypes(centreId);
  const { data: docs = [], isLoading } = useSevadarDocuments(sevadarId);
  const upload = useUploadSevadarDocument(sevadarId);
  const del = useDeleteSevadarDocument(sevadarId);

  const [documentTypeId, setDocumentTypeId] = React.useState("");
  const [documentDate, setDocumentDate] = React.useState("");
  const fileRef = React.useRef<HTMLInputElement>(null);

  function handleUpload(e: React.FormEvent) {
    e.preventDefault();
    const file = fileRef.current?.files?.[0];
    if (!file) {
      toast.error("Choose a file first");
      return;
    }
    if (!documentTypeId) {
      toast.error("Choose a document type");
      return;
    }
    upload.mutate(
      { file, documentTypeId, documentDate: documentDate || null },
      {
        onSuccess: () => {
          toast.success("Document uploaded");
          setDocumentTypeId("");
          setDocumentDate("");
          if (fileRef.current) fileRef.current.value = "";
        },
        onError: (err: unknown) => {
          const detail = (err as { response?: { data?: { detail?: string } } })
            ?.response?.data?.detail;
          toast.error(detail || "Could not upload document");
        },
      },
    );
  }

  function handleDelete(id: string) {
    if (!window.confirm("Remove this document?")) return;
    del.mutate(id, {
      onSuccess: () => toast.success("Document removed"),
      onError: () => toast.error("Could not remove document"),
    });
  }

  return (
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
          No document types configured yet. An admin can add some in Settings →
          Document types.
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
            <Field label="Date">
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
              {d.document_date ? ` · ${d.document_date}` : ""}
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
  );
}

function IdQr({
  s,
  name,
  centreName,
}: {
  s: SevadarDetail;
  name: string;
  centreName: string;
}) {
  const qrRef = React.useRef<HTMLDivElement>(null);
  const regenerate = useRegenerateQrCode(s.id);
  const revert = useRevertQrCode(s.id);
  // The sevadar's real check-in token — opaque, not a deep-link, so scanning
  // it can't be used to browse to the profile directly.
  const qrValue = s.qr_code ?? "";

  function downloadQr() {
    const canvas = qrRef.current?.querySelector("canvas");
    if (!canvas) return;
    const a = document.createElement("a");
    a.href = canvas.toDataURL("image/png");
    a.download = `sevadar-${s.id.slice(0, 8)}-qr.png`;
    a.click();
  }

  function handleRegenerate() {
    if (
      !window.confirm(
        "Generate a new QR code? The old one will stop working (you can revert once).",
      )
    )
      return;
    regenerate.mutate(undefined, {
      onSuccess: () => toast.success("New QR code generated"),
      onError: () => toast.error("Could not regenerate QR code"),
    });
  }

  function handleRevert() {
    revert.mutate(undefined, {
      onSuccess: () => toast.success("Reverted to the previous QR code"),
      onError: () => toast.error("Could not revert QR code"),
    });
  }

  return (
    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 24 }}>
      <Section title="ID Card">
        <div
          style={{
            borderRadius: 16,
            overflow: "hidden",
            boxShadow: "var(--shadow)",
            background: "oklch(0.32 0.035 274)",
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
              <div style={{ fontSize: 10.5, color: "oklch(0.75 0.03 274)" }}>
                RSSB Australia · Sevadar
              </div>
            </div>
            <Badge kind="gray">
              <Icon name="id" /> ID Active
            </Badge>
          </div>
          <div className="row" style={{ gap: 14, padding: "6px 18px 20px" }}>
            <Avatar name={name} size={62} square src={fileUrl(s.photo_url)} />
            <div>
              <div style={{ fontWeight: 800, fontSize: 17 }}>{name}</div>
              <div
                style={{
                  fontSize: 12,
                  color: "oklch(0.8 0.02 274)",
                  marginTop: 3,
                }}
              >
                {s.id.slice(0, 8)}
              </div>
              <div style={{ fontSize: 12, color: "oklch(0.8 0.02 274)" }}>
                {centreName} · {s.current_seva?.category ?? "Sevadar"}
              </div>
            </div>
          </div>
        </div>
      </Section>
      <Section title="QR code">
        <div className="card card-pad" style={{ textAlign: "center" }}>
          {qrValue ? (
            <div
              ref={qrRef}
              style={{ width: 150, height: 150, margin: "0 auto 12px" }}
            >
              <QRCodeCanvas
                value={qrValue}
                size={512}
                level="M"
                marginSize={2}
                style={{
                  width: 150,
                  height: 150,
                  borderRadius: 10,
                  border: "1px solid var(--line)",
                }}
              />
            </div>
          ) : (
            <div
              className="faint"
              style={{
                width: 150,
                height: 150,
                margin: "0 auto 12px",
                borderRadius: 10,
                border: "1px dashed var(--line)",
                display: "grid",
                placeItems: "center",
                fontSize: 12.5,
              }}
            >
              No QR code yet
            </div>
          )}
          <div className="faint" style={{ fontSize: 12.5 }}>
            Scan at events for instant check-in
          </div>
          <div
            className="row"
            style={{
              gap: 8,
              justifyContent: "center",
              marginTop: 12,
              flexWrap: "wrap",
            }}
          >
            <button
              className="btn btn-ghost btn-sm"
              onClick={downloadQr}
              disabled={!qrValue}
            >
              <Icon name="download" /> Download QR
            </button>
            <button
              className="btn btn-ghost btn-sm"
              onClick={handleRegenerate}
              disabled={regenerate.isPending}
            >
              <Icon name="rotation" />{" "}
              {regenerate.isPending ? "Generating…" : "Regenerate"}
            </button>
            {s.has_previous_qr_code && (
              <button
                className="btn btn-ghost btn-sm"
                onClick={handleRevert}
                disabled={revert.isPending}
              >
                {revert.isPending ? "Reverting…" : "Revert"}
              </button>
            )}
          </div>
        </div>
      </Section>
    </div>
  );
}
