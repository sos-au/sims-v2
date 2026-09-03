"use client";

/**
 * Edit sevadar — FULL PAGE form (per the design rule: edit forms are pages,
 * not drawers). Loads current values, PATCHes the changed fields, returns to
 * the profile on save.
 *
 * Covers every editable part of the profile:
 *  - Personal details (incl. suburb)
 *  - Sevadar details (occupations, year initiated, status, init/induction, comments)
 *  - Languages       (toggleable chips, sent as language_ids)
 *  - Certificates    (repeatable rows, sent with review state)
 */
import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import {
  useSevadar,
  useUpdateSevadar,
  useLanguageCatalog,
  useCertTypeCatalog,
  type CatalogItem,
  type SevadarUpdate,
} from "@/lib/people-api";
import type {
  ContactPreference,
  Gender,
  SevadarDetail,
  Title,
} from "@/lib/api-types";
import { fileUrl } from "@/lib/api";
import { useUploadCertificateEvidence } from "@/lib/certificate-evidence-api";
import { getTodayIsoDate } from "@/lib/utils";
import { formatApiError } from "@/lib/api-error";

const inputStyle: React.CSSProperties = {
  border: "1px solid var(--line-strong)",
  borderRadius: 9,
  padding: "9px 12px",
  fontSize: 14,
  color: "var(--ink)",
  background: "var(--surface)",
  outline: "none",
  width: "100%",
};

/** One editable certificate row in local form state. */
interface CertRow {
  key: string;
  certificate_type_id: string;
  id_number: string;
  expiry_date: string;
  review_status: "NOT_SIGHTED" | "SIGHTED";
  /** Chosen but not yet sent — the scan endpoint needs a saved row's id. */
  file: File | null;
  /** A scan already held for this certificate, so the control offers replace. */
  existing_file_id: string | null;
}

const SCAN_ACCEPT = ".pdf,.png,.jpg,.jpeg,.doc,.docx";

/** Sized to the row's inputs so the scan controls sit on the same baseline. */
const scanButtonStyle: React.CSSProperties = {
  flex: "1 1 0",
  minWidth: 0,
  height: 38,
  padding: "0 10px",
};

let certKeySeq = 0;
function blankCertRow(): CertRow {
  certKeySeq += 1;
  return {
    key: `cert-${certKeySeq}`,
    certificate_type_id: "",
    id_number: "",
    expiry_date: "",
    review_status: "NOT_SIGHTED",
    file: null,
    existing_file_id: null,
  };
}

/** Relationship enum options for an emergency contact (value = UPPERCASE enum). */
const RELATIONSHIPS: { value: string; label: string }[] = [
  { value: "PARENT", label: "Parent" },
  { value: "SPOUSE", label: "Spouse" },
  { value: "SIBLING", label: "Sibling" },
  { value: "CHILD", label: "Child" },
  { value: "FAMILY", label: "Family" },
  { value: "FRIEND", label: "Friend" },
  { value: "OTHER", label: "Other" },
];

/** One editable emergency-contact row in local form state. */
interface ContactRow {
  key: string;
  name: string;
  phone: string;
  relationship: string;
  is_primary: boolean;
}

let contactKeySeq = 0;
function blankContactRow(relationship = ""): ContactRow {
  contactKeySeq += 1;
  return {
    key: `contact-${contactKeySeq}`,
    name: "",
    phone: "",
    relationship,
    is_primary: false,
  };
}

function Field({
  label,
  children,
  required,
}: {
  label: string;
  children: React.ReactNode;
  required?: boolean;
}) {
  return (
    <label className="col" style={{ gap: 6 }}>
      <span
        style={{ fontSize: 12.5, fontWeight: 700, color: "var(--ink-soft)" }}
      >
        {label}
        {required && (
          <span aria-hidden="true" style={{ color: "var(--danger)" }}>
            {" "}
            *
          </span>
        )}
        {required && <span className="sr-only"> (required)</span>}
      </span>
      {children}
    </label>
  );
}

/** A labelled checkbox toggle styled to match the design language. */
function Toggle({
  label,
  checked,
  onChange,
  style,
}: {
  label: string;
  checked: boolean;
  onChange: (v: boolean) => void;
  style?: React.CSSProperties;
}) {
  return (
    <label
      className="row"
      style={{
        gap: 10,
        cursor: "pointer",
        padding: "10px 12px",
        borderRadius: 10,
        border: "1px solid " + (checked ? "var(--indigo-tint)" : "var(--line)"),
        background: checked ? "var(--indigo-tint2)" : "var(--surface)",
        boxSizing: "border-box",
        ...style,
      }}
    >
      <span
        aria-hidden
        style={{
          display: "inline-grid",
          placeItems: "center",
          width: 22,
          height: 22,
          borderRadius: 6,
          flexShrink: 0,
          background: checked ? "var(--indigo)" : "var(--paper-2)",
          color: checked ? "white" : "var(--line-strong)",
          border:
            "1px solid " + (checked ? "var(--indigo)" : "var(--line-strong)"),
        }}
      >
        {checked && <Icon name="check" style={{ width: 14, height: 14 }} />}
      </span>
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        style={{ position: "absolute", opacity: 0, width: 0, height: 0 }}
      />
      <span style={{ fontSize: 13.5, fontWeight: 700, color: "var(--ink)" }}>
        {label}
      </span>
    </label>
  );
}

export default function EditSevadarPage() {
  const params = useParams<{ sevadarId: string }>();
  const { data: sevadar, isLoading } = useSevadar(params.sevadarId);
  const languageQuery = useLanguageCatalog();
  const certQuery = useCertTypeCatalog(sevadar?.centre_id);

  if (isLoading || !sevadar || languageQuery.isLoading || certQuery.isLoading) {
    return (
      <div className="page fade-in">
        <div className="empty card card-pad" style={{ padding: "60px 30px" }}>
          <span className="faint">Loading…</span>
        </div>
      </div>
    );
  }

  return (
    <EditSevadarForm
      key={sevadar.id}
      certCatalog={certQuery.data ?? []}
      languageCatalog={languageQuery.data ?? []}
      sevadar={sevadar}
      sevadarId={params.sevadarId}
    />
  );
}

function sevadarToForm(sevadar: SevadarDetail): SevadarUpdate {
  return {
    first_name: sevadar.first_name ?? "",
    title: sevadar.title ? (sevadar.title as Title) : null,
    middle_name: sevadar.middle_name ?? "",
    last_name: sevadar.last_name ?? "",
    gender: (sevadar.gender ?? "") as Gender,
    mobile: sevadar.mobile ?? "",
    alt_phone: sevadar.alt_phone ?? "",
    email: sevadar.email ?? "",
    suburb: sevadar.suburb ?? "",
    contact_preference: (sevadar.contact_preference ??
      "UNSPECIFIED") as ContactPreference,
    comments: sevadar.comments ?? "",
    status: sevadar.status as SevadarUpdate["status"],
    birth_year: sevadar.birth_year ?? null,
    year_initiated: sevadar.year_initiated ?? null,
    is_initiated: sevadar.is_initiated ?? false,
    induction_completed: sevadar.induction_completed ?? false,
    induction_completed_at: sevadar.induction_completed_at ?? null,
    current_occupation: sevadar.current_occupation ?? "",
    relevant_experience_yrs: sevadar.relevant_experience_yrs ?? null,
    general_comments: sevadar.general_comments ?? "",
  };
}

function resolveLanguageIds(
  sevadar: SevadarDetail,
  languageCatalog: CatalogItem[],
): string[] {
  const want = new Set(sevadar.languages ?? []);
  return languageCatalog.filter((c) => want.has(c.name)).map((c) => c.id);
}

function sevadarCertRows(
  sevadar: SevadarDetail,
  certCatalog: CatalogItem[],
): CertRow[] {
  const byName = new Map(certCatalog.map((c) => [c.name, c.id]));
  return (sevadar.certificates ?? []).map((c) => ({
    ...blankCertRow(),
    certificate_type_id: byName.get(c.name) ?? "",
    id_number: c.id_number ?? "",
    expiry_date: c.expiry_date ?? "",
    review_status: normaliseReviewStatus(c.review_status),
    existing_file_id: c.has_evidence ? (c.file_id ?? null) : null,
  }));
}

function normaliseReviewStatus(
  value: string | null | undefined,
): CertRow["review_status"] {
  return value === "SIGHTED" ? "SIGHTED" : "NOT_SIGHTED";
}

function sevadarContactRows(sevadar: SevadarDetail): ContactRow[] {
  return (sevadar.emergency_contacts ?? []).map((c) => ({
    ...blankContactRow(),
    name: c.name ?? "",
    phone: c.phone ?? "",
    relationship: c.relationship ?? "",
    is_primary: c.is_primary ?? false,
  }));
}

function EditSevadarForm({
  certCatalog,
  languageCatalog,
  sevadar: s,
  sevadarId,
}: {
  certCatalog: CatalogItem[];
  languageCatalog: CatalogItem[];
  sevadar: SevadarDetail;
  sevadarId: string;
}) {
  const router = useRouter();
  const { centre, centres } = useCentre();
  const update = useUpdateSevadar(sevadarId);
  const uploadEvidence = useUploadCertificateEvidence(sevadarId);
  const scanInputRefs = React.useRef<Record<string, HTMLInputElement | null>>(
    {},
  );

  const [form, setForm] = React.useState<SevadarUpdate>(() => sevadarToForm(s));
  const [langIds, setLangIds] = React.useState<string[]>(() =>
    resolveLanguageIds(s, languageCatalog),
  );
  const [certs, setCerts] = React.useState<CertRow[]>(() =>
    sevadarCertRows(s, certCatalog),
  );
  const [contacts, setContacts] = React.useState<ContactRow[]>(() =>
    sevadarContactRows(s),
  );
  const [submitError, setSubmitError] = React.useState<string | null>(null);

  // Under-14 emphasis: a parent/guardian contact is expected.
  const displayTimeZone =
    centres.find((item) => item.id === s.centre_id)?.timezone ??
    centre?.timezone;
  const age =
    s?.birth_year != null
      ? Number(getTodayIsoDate(displayTimeZone).slice(0, 4)) - s.birth_year
      : null;
  const isUnder14 = age != null && age < 14;

  const set = (k: keyof SevadarUpdate, v: string | number | boolean | null) =>
    setForm((f) => ({ ...f, [k]: v }));

  const toggleLang = (id: string) =>
    setLangIds((cur) =>
      cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id],
    );

  const setCert = (key: string, patch: Partial<CertRow>) =>
    setCerts((cur) => cur.map((r) => (r.key === key ? { ...r, ...patch } : r)));

  const addCert = () => setCerts((cur) => [...cur, blankCertRow()]);

  const removeCert = (key: string) =>
    setCerts((cur) => cur.filter((r) => r.key !== key));

  const setContact = (key: string, patch: Partial<ContactRow>) =>
    setContacts((cur) =>
      cur.map((r) => (r.key === key ? { ...r, ...patch } : r)),
    );

  // Default a new row's relationship to PARENT for under-14s, otherwise unset.
  const addContact = () =>
    setContacts((cur) => [...cur, blankContactRow(isUnder14 ? "PARENT" : "")]);

  const removeContact = (key: string) =>
    setContacts((cur) => cur.filter((r) => r.key !== key));

  const onSave = async () => {
    setSubmitError(null);
    // Always required: the sangat person cannot be stored without these.
    if (!(form.first_name ?? "").trim())
      return toast.error("First name is required");
    if (!(form.last_name ?? "").trim())
      return toast.error("Family name is required");
    if (!form.gender) return toast.error("Gender is required");
    if (!form.status) return toast.error("Status is required");
    // The rest complete a full application and are only demanded for Active;
    // a Pipeline or Blocked record may legitimately leave them blank.
    if (form.status === "Active") {
      if (!form.title) return toast.error("Title is required to activate");
      if (form.birth_year == null)
        return toast.error("Birth year is required to activate");
      if (!(form.mobile ?? "").trim())
        return toast.error("Mobile is required to activate");
      if (!(form.email ?? "").trim())
        return toast.error("Email is required to activate");
      if (!(form.current_occupation ?? "").trim())
        return toast.error("Current occupation is required to activate");
    }
    const payload: SevadarUpdate = {
      ...form,
      title: form.title || null,
      language_ids: langIds,
      certificates: certs
        .filter((r) => r.certificate_type_id)
        .map((r) => ({
          certificate_type_id: r.certificate_type_id,
          id_number: r.id_number.trim() || null,
          expiry_date: r.expiry_date || null,
          review_status: r.review_status,
        })),
      emergency_contacts: contacts
        .filter((r) => r.name.trim())
        .map((r) => ({
          name: r.name.trim(),
          phone: r.phone.trim() || null,
          relationship: r.relationship || null,
          is_primary: r.is_primary,
        })),
    };
    let saved: SevadarDetail;
    try {
      saved = await update.mutateAsync(payload);
    } catch (error) {
      const message = formatApiError(
        error,
        "Could not save changes. Check the required fields and try again.",
      );
      setSubmitError(message);
      toast.error(message);
      return;
    }

    // Certificate ids are minted fresh by every save, so a scan can only be
    // attached once the server has returned the rows it wrote. Match on type
    // name — the API allows each certificate type at most once per sevadar.
    const idByName = new Map(
      (saved.certificates ?? []).map((c) => [c.name, c.id]),
    );
    const nameById = new Map(certCatalog.map((c) => [c.id, c.name]));
    const failed: string[] = [];
    const uploaded = new Map<string, string>();

    for (const row of certs) {
      if (!row.file || !row.certificate_type_id) continue;
      const name = nameById.get(row.certificate_type_id);
      const certificateId = name ? idByName.get(name) : undefined;
      if (!certificateId) {
        failed.push(name ?? "Certificate");
        continue;
      }
      try {
        const stored = await uploadEvidence.mutateAsync({
          certificateId,
          file: row.file,
        });
        uploaded.set(row.key, stored.file_id);
      } catch {
        failed.push(name ?? "Certificate");
      }
    }

    if (failed.length > 0) {
      // Details saved; only some scans failed, so keep the user here to retry
      // and leave every failed row's file selected.
      setCerts((cur) =>
        cur.map((r) => {
          const fileId = uploaded.get(r.key);
          return fileId ? { ...r, file: null, existing_file_id: fileId } : r;
        }),
      );
      const message = `Saved, but could not upload: ${failed.join(", ")}. Retry below.`;
      setSubmitError(message);
      toast.error(message);
      return;
    }

    toast.success(
      saved.status === "Active"
        ? "Application complete — Sevadar is now Active"
        : "Sevadar updated",
    );
    router.push(`/sevadars/${sevadarId}`);
  };

  return (
    <div className="page fade-in field-sheet field-sheet-form">
      <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
        <Link className="btn btn-ghost btn-sm" href={`/sevadars/${sevadarId}`}>
          <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> Back to
          profile
        </Link>
      </div>

      <div className="page-head">
        <div>
          <div className="eyebrow">Edit sevadar</div>
          <h1 className="title">
            {[form.first_name, form.last_name].filter(Boolean).join(" ") ||
              "Sevadar"}
          </h1>
        </div>
      </div>
      {submitError && (
        <div className="task8-form-error" role="alert">
          <Icon
            name="warning"
            style={{ width: 16, height: 16, flexShrink: 0 }}
          />
          <p>{submitError}</p>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={onSave}
          >
            Try again
          </button>
        </div>
      )}

      {/* 1. Personal details */}
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
          Personal details
        </h2>
        <p className="faint" style={{ fontSize: 12.5, margin: "0 0 14px" }}>
          Fields marked * are required to set the status to Active. A Pipeline
          record may leave the rest blank.
        </p>
        <div className="task8-form-grid">
          <Field label="Title" required>
            <select
              style={inputStyle}
              value={form.title ?? ""}
              onChange={(e) =>
                set("title", e.target.value ? (e.target.value as Title) : null)
              }
            >
              <option value="">—</option>
              <option value="MR">Mr</option>
              <option value="MRS">Mrs</option>
              <option value="MS">Ms</option>
              <option value="OTHER">Other</option>
            </select>
          </Field>
          <Field label="First name" required>
            <input
              style={inputStyle}
              value={form.first_name ?? ""}
              onChange={(e) => set("first_name", e.target.value)}
            />
          </Field>
          <Field label="Middle name">
            <input
              style={inputStyle}
              value={form.middle_name ?? ""}
              onChange={(e) => set("middle_name", e.target.value)}
            />
          </Field>
          <Field label="Family name" required>
            <input
              style={inputStyle}
              value={form.last_name ?? ""}
              onChange={(e) => set("last_name", e.target.value)}
            />
          </Field>
          <Field label="Gender" required>
            <select
              style={inputStyle}
              value={form.gender ?? ""}
              onChange={(e) => set("gender", e.target.value as Gender)}
            >
              <option value="">—</option>
              <option value="MALE">Male</option>
              <option value="FEMALE">Female</option>
            </select>
          </Field>
          <Field label="Birth year" required>
            <input
              style={inputStyle}
              type="number"
              value={form.birth_year ?? ""}
              onChange={(e) =>
                set(
                  "birth_year",
                  e.target.value ? Number(e.target.value) : null,
                )
              }
            />
          </Field>
          <Field label="Mobile" required>
            <input
              style={inputStyle}
              value={form.mobile ?? ""}
              onChange={(e) => set("mobile", e.target.value)}
            />
          </Field>
          <Field label="Alternative phone">
            <input
              style={inputStyle}
              value={form.alt_phone ?? ""}
              onChange={(e) => set("alt_phone", e.target.value)}
            />
          </Field>
          <Field label="Email" required>
            <input
              style={inputStyle}
              value={form.email ?? ""}
              onChange={(e) => set("email", e.target.value)}
            />
          </Field>
          <Field label="Suburb">
            <input
              style={inputStyle}
              value={form.suburb ?? ""}
              onChange={(e) => set("suburb", e.target.value)}
            />
          </Field>
          <Field label="Contact preference">
            <select
              style={inputStyle}
              value={form.contact_preference ?? "UNSPECIFIED"}
              onChange={(e) =>
                set("contact_preference", e.target.value as ContactPreference)
              }
            >
              <option value="UNSPECIFIED">Not specified</option>
              <option value="YES">Yes</option>
              <option value="NO">No</option>
            </select>
          </Field>
        </div>
        <div style={{ marginTop: 16 }}>
          <Field label="Comments">
            <textarea
              style={{ ...inputStyle, minHeight: 78, resize: "vertical" }}
              value={form.comments ?? ""}
              onChange={(e) => set("comments", e.target.value)}
            />
          </Field>
        </div>
      </div>

      {/* 2. Sevadar details */}
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 16 }}>
          Sevadar details
        </h2>
        <div className="task8-form-grid">
          <div style={{ alignSelf: "end", width: "100%" }}>
            <Toggle
              label="Is initiated"
              checked={!!form.is_initiated}
              onChange={(v) => set("is_initiated", v)}
              style={{ width: "100%" }}
            />
          </div>
          <Field label="Year initiated">
            <input
              style={inputStyle}
              type="number"
              value={form.year_initiated ?? ""}
              onChange={(e) =>
                set(
                  "year_initiated",
                  e.target.value ? Number(e.target.value) : null,
                )
              }
            />
          </Field>
          <Field label="Status" required>
            <select
              style={inputStyle}
              value={form.status ?? "Pipeline"}
              onChange={(e) => set("status", e.target.value)}
            >
              <option value="Active">Active</option>
              <option value="Cancelled">Cancelled</option>
              <option value="On Break">On Break</option>
              <option value="Pipeline">Pipeline</option>
              <option value="Closed">Closed</option>
              <option value="Blocked">Blocked</option>
            </select>
          </Field>
          <Field label="Current occupation" required>
            <input
              style={inputStyle}
              value={form.current_occupation ?? ""}
              onChange={(e) => set("current_occupation", e.target.value)}
            />
          </Field>
          <Field label="Relevant work experience (years)">
            <input
              style={inputStyle}
              type="number"
              min={0}
              step="0.1"
              value={form.relevant_experience_yrs ?? ""}
              onChange={(e) =>
                set(
                  "relevant_experience_yrs",
                  e.target.value ? Number(e.target.value) : null,
                )
              }
            />
          </Field>
        </div>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "1fr 1fr",
            gap: 12,
            marginTop: 16,
          }}
        >
          <Toggle
            label="Induction completed"
            checked={!!form.induction_completed}
            onChange={(v) => set("induction_completed", v)}
            style={{ width: "100%" }}
          />
        </div>

        {form.induction_completed && (
          <div style={{ marginTop: 12, maxWidth: 220 }}>
            <Field label="Induction completed on">
              <input
                type="date"
                style={inputStyle}
                value={form.induction_completed_at ?? ""}
                onChange={(e) =>
                  set("induction_completed_at", e.target.value || null)
                }
              />
            </Field>
          </div>
        )}

        <div style={{ marginTop: 16 }}>
          <Field label="General comments">
            <textarea
              style={{
                ...inputStyle,
                minHeight: 92,
                resize: "vertical",
                lineHeight: 1.5,
              }}
              value={form.general_comments ?? ""}
              onChange={(e) => set("general_comments", e.target.value)}
            />
          </Field>
        </div>
      </div>

      {/* Languages */}
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
          Languages
        </h2>
        <p className="faint" style={{ fontSize: 12.5, margin: "0 0 14px" }}>
          Select every language this sevadar speaks.
        </p>
        {languageCatalog.length === 0 ? (
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            No languages in the catalogue yet. Seed reference data, then
            refresh.
          </p>
        ) : (
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            {languageCatalog.map((lg) => {
              const on = langIds.includes(lg.id);
              return (
                <button
                  key={lg.id}
                  type="button"
                  className={"chip" + (on ? " on" : "")}
                  onClick={() => toggleLang(lg.id)}
                >
                  {on && <Icon name="check" />}
                  {lg.name}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* 5. Certificates */}
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <div
          className="row"
          style={{ justifyContent: "space-between", marginBottom: 4 }}
        >
          <h2 className="sec" style={{ fontSize: 14 }}>
            Certificates &amp; licences
          </h2>
          <button
            type="button"
            className="btn btn-soft btn-sm"
            onClick={addCert}
          >
            <Icon name="plus" /> Add certificate
          </button>
        </div>
        <p className="faint" style={{ fontSize: 12.5, margin: "0 0 14px" }}>
          Each row records a certificate type, its reference number, expiry and
          an optional scan. Scans upload when you save.
        </p>

        {certs.length === 0 ? (
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            No certificates yet. Use “Add certificate” to record one.
          </p>
        ) : (
          <div className="col" style={{ gap: 12 }}>
            {certs.map((row) => (
              <div
                key={row.key}
                className="task8-repeatable-grid task8-certificate-grid"
              >
                <Field label="Certificate type">
                  <select
                    style={inputStyle}
                    value={row.certificate_type_id}
                    onChange={(e) =>
                      setCert(row.key, { certificate_type_id: e.target.value })
                    }
                  >
                    <option value="">Select type…</option>
                    {certCatalog.map((c) => (
                      <option
                        key={c.id}
                        value={c.id}
                        disabled={certs.some(
                          (candidate) =>
                            candidate.key !== row.key &&
                            candidate.certificate_type_id === c.id,
                        )}
                      >
                        {c.name}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="ID / licence no.">
                  <input
                    style={inputStyle}
                    value={row.id_number}
                    onChange={(e) =>
                      setCert(row.key, { id_number: e.target.value })
                    }
                  />
                </Field>
                <Field label="Expiry date">
                  <input
                    style={inputStyle}
                    type="date"
                    value={row.expiry_date}
                    onChange={(e) =>
                      setCert(row.key, { expiry_date: e.target.value })
                    }
                  />
                </Field>
                <Field label="Verification status">
                  <select
                    style={inputStyle}
                    value={row.review_status}
                    onChange={(e) =>
                      setCert(row.key, {
                        review_status: e.target
                          .value as CertRow["review_status"],
                      })
                    }
                  >
                    <option value="NOT_SIGHTED">Not sighted</option>
                    <option value="SIGHTED">Sighted</option>
                  </select>
                </Field>
                {/* Not a Field: its <label> would re-open the picker on any click. */}
                <div className="col" style={{ gap: 6, minWidth: 0 }}>
                  <span
                    style={{
                      fontSize: 12.5,
                      fontWeight: 700,
                      color: "var(--ink-soft)",
                    }}
                  >
                    Scan
                  </span>
                  <input
                    ref={(el) => {
                      scanInputRefs.current[row.key] = el;
                    }}
                    type="file"
                    accept={SCAN_ACCEPT}
                    style={{ display: "none" }}
                    onChange={(e) =>
                      setCert(row.key, { file: e.target.files?.[0] ?? null })
                    }
                  />
                  <div className="row" style={{ gap: 6, minWidth: 0 }}>
                    {row.existing_file_id && (
                      <a
                        className="btn btn-ghost"
                        href={fileUrl(`/api/v1/files/${row.existing_file_id}`)}
                        target="_blank"
                        rel="noreferrer"
                        style={scanButtonStyle}
                      >
                        View scan
                      </a>
                    )}
                    <button
                      type="button"
                      className="btn btn-ghost"
                      onClick={() => scanInputRefs.current[row.key]?.click()}
                      title={row.file?.name}
                      style={scanButtonStyle}
                    >
                      {row.existing_file_id || row.file
                        ? "Replace scan"
                        : "Choose"}
                    </button>
                    {row.file && (
                      <button
                        type="button"
                        className="btn btn-ghost"
                        onClick={() => {
                          const input = scanInputRefs.current[row.key];
                          if (input) input.value = "";
                          setCert(row.key, { file: null });
                        }}
                        aria-label="Clear chosen scan"
                        title={row.file.name}
                        style={{ ...scanButtonStyle, flex: "0 0 auto" }}
                      >
                        <Icon name="x" />
                      </button>
                    )}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => removeCert(row.key)}
                  aria-label="Remove certificate"
                  style={{ height: 38 }}
                >
                  <Icon name="x" />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Emergency contacts */}
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <div
          className="row"
          style={{ justifyContent: "space-between", marginBottom: 4 }}
        >
          <h2 className="sec" style={{ fontSize: 14 }}>
            Emergency contacts
          </h2>
          <button
            type="button"
            className="btn btn-soft btn-sm"
            onClick={addContact}
          >
            <Icon name="plus" /> Add contact
          </button>
        </div>
        <p className="faint" style={{ fontSize: 12.5, margin: "0 0 14px" }}>
          Who to reach in an emergency. Mark the main person as primary.
        </p>

        {isUnder14 && (
          <div
            className="row"
            style={{
              gap: 8,
              alignItems: "center",
              padding: "8px 12px",
              marginBottom: 14,
              borderRadius: 9,
              fontSize: 12.5,
              fontWeight: 600,
              color: "var(--warn-ink, var(--ink))",
              background: "var(--warn-tint, var(--surface-2))",
              border: "1px solid var(--warn-tint, var(--line))",
            }}
          >
            <Icon
              name="warning"
              style={{ width: 15, height: 15, flexShrink: 0 }}
            />
            Under 14 — a parent/guardian contact is required.
          </div>
        )}

        {contacts.length === 0 ? (
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            No emergency contacts yet. Use “Add contact” to record one.
          </p>
        ) : (
          <div className="col" style={{ gap: 12 }}>
            {contacts.map((row) => (
              <div key={row.key} className="task8-repeatable-grid">
                <Field label="Name">
                  <input
                    style={inputStyle}
                    value={row.name}
                    onChange={(e) =>
                      setContact(row.key, { name: e.target.value })
                    }
                  />
                </Field>
                <Field label="Phone">
                  <input
                    style={inputStyle}
                    value={row.phone}
                    onChange={(e) =>
                      setContact(row.key, { phone: e.target.value })
                    }
                  />
                </Field>
                <Field label="Relationship">
                  <select
                    style={inputStyle}
                    value={row.relationship}
                    onChange={(e) =>
                      setContact(row.key, { relationship: e.target.value })
                    }
                  >
                    <option value="">Select…</option>
                    {RELATIONSHIPS.map((r) => (
                      <option key={r.value} value={r.value}>
                        {r.label}
                      </option>
                    ))}
                  </select>
                </Field>
                <label
                  className="row"
                  style={{
                    gap: 7,
                    height: 38,
                    alignItems: "center",
                    cursor: "pointer",
                    fontSize: 13,
                    fontWeight: 700,
                    color: "var(--ink-soft)",
                  }}
                >
                  <input
                    type="checkbox"
                    checked={row.is_primary}
                    onChange={(e) =>
                      setContact(row.key, { is_primary: e.target.checked })
                    }
                  />
                  Primary
                </label>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => removeContact(row.key)}
                  aria-label="Remove contact"
                  style={{ height: 38 }}
                >
                  <Icon name="x" />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* sticky footer */}
      <div
        className="row"
        style={{
          justifyContent: "flex-end",
          gap: 10,
          position: "sticky",
          bottom: 0,
          background: "var(--paper)",
          padding: "14px 0",
          borderTop: "1px solid var(--line)",
        }}
      >
        <Link className="btn btn-ghost" href={`/sevadars/${sevadarId}`}>
          Cancel
        </Link>
        <button
          className="btn btn-primary"
          disabled={update.isPending}
          onClick={onSave}
        >
          <Icon name="check" /> {update.isPending ? "Saving…" : "Save changes"}
        </button>
      </div>
    </div>
  );
}
