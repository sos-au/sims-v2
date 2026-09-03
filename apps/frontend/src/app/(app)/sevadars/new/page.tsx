"use client";

/**
 * Add sevadar — FULL PAGE form. Creates a new sangat person + sevadar in one step,
 * scoped to the current centre, then opens the new profile.
 *
 * At full parity with the Edit form — every editable part of the profile is
 * captured here, just starting blank (no seeding):
 *  - Personal details (incl. suburb)
 *  - Sevadar details (occupations, year initiated, status, init/induction, comments)
 *  - Languages       (toggleable chips, sent as language_ids)
 *  - Certificates    (repeatable rows, sent as {certificate_type_id, id_number, expiry_date})
 *  - Emergency contacts (repeatable rows, sent as {name, phone, relationship, is_primary})
 */
import * as React from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { DuplicateReviewDialog } from "@/components/sangat/duplicate-review-dialog";
import { useCentre } from "@/components/centre-context";
import { SuburbInput } from "@/components/suburb-input";
import {
  useRegisterSevadar,
  useLanguageCatalog,
  useCertTypeCatalog,
  type SevadarRegister,
} from "@/lib/people-api";
import type {
  DuplicateCandidate,
  DuplicateReviewInput,
} from "@/lib/duplicate-matching-api";
import { useSangat } from "@/lib/sangat-api";
import { registrationErrorMessage } from "@/lib/sevadar-registration-api";
import type { SangatDetail } from "@/lib/api-types";
import type { Gender, Title } from "@/lib/api-types";
import { getTodayIsoDate } from "@/lib/utils";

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
}

let certKeySeq = 0;
function blankCertRow(): CertRow {
  certKeySeq += 1;
  return {
    key: `cert-${certKeySeq}`,
    certificate_type_id: "",
    id_number: "",
    expiry_date: "",
    review_status: "NOT_SIGHTED",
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
function isDuplicateCandidate(value: unknown): value is DuplicateCandidate {
  if (value === null || typeof value !== "object") return false;
  return (
    "candidate_id" in value &&
    typeof value.candidate_id === "string" &&
    "score" in value &&
    typeof value.score === "number" &&
    "emergency_contacts" in value &&
    Array.isArray(value.emergency_contacts)
  );
}

function duplicateReviewDetail(error: unknown): {
  code: string | null;
  candidates: DuplicateCandidate[];
} | null {
  if (error === null || typeof error !== "object" || !("response" in error)) {
    return null;
  }
  const response = error.response;
  if (
    response === null ||
    typeof response !== "object" ||
    !("data" in response)
  ) {
    return null;
  }
  const data = response.data;
  if (data === null || typeof data !== "object" || !("detail" in data)) {
    return null;
  }
  const detail = data.detail;
  if (detail === null || typeof detail !== "object") return null;
  const code =
    "code" in detail && typeof detail.code === "string" ? detail.code : null;
  const rawCandidates = "candidates" in detail ? detail.candidates : null;
  return {
    code,
    candidates: Array.isArray(rawCandidates)
      ? rawCandidates.filter(isDuplicateCandidate)
      : [],
  };
}

function Field({
  label,
  required,
  children,
}: {
  label: string;
  required?: boolean;
  children: React.ReactNode;
}) {
  return (
    <label className="col" style={{ gap: 6 }}>
      <span
        style={{ fontSize: 12.5, fontWeight: 700, color: "var(--ink-soft)" }}
      >
        {label}
        {required && <span style={{ color: "var(--discont)" }}> *</span>}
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

export default function AddSevadarPage() {
  const searchParams = useSearchParams();
  const sangatId = searchParams.get("sangat_id");
  const { data: prefill, isLoading: prefillLoading } = useSangat(
    sangatId ?? undefined,
  );

  if (sangatId && (prefillLoading || !prefill)) {
    return (
      <div className="page fade-in">
        <div className="empty card card-pad" style={{ padding: "60px 30px" }}>
          <span className="faint">Loading…</span>
        </div>
      </div>
    );
  }

  return (
    <AddSevadarForm
      key={sangatId ?? "new"}
      sangatId={sangatId}
      prefill={prefill ?? null}
    />
  );
}

function initialRegisterForm(prefill: SangatDetail | null): SevadarRegister {
  return {
    centre_id: "",
    first_name: prefill?.first_name ?? "",
    title: prefill?.title ? (prefill.title as Title) : null,
    middle_name: prefill?.middle_name ?? "",
    last_name: prefill?.last_name ?? "",
    gender: (prefill?.gender ?? "") as Gender,
    mobile: prefill?.mobile ?? "",
    alt_phone: prefill?.alt_phone ?? "",
    email: "",
    suburb: prefill?.suburb ?? "",
    birth_year: null,
    year_initiated: null,
    is_initiated: false,
    induction_completed: false,
    current_occupation: "",
    relevant_experience_yrs: null,
    general_comments: "",
    status: "Active",
  };
}

function AddSevadarForm({
  sangatId,
  prefill,
}: {
  sangatId: string | null;
  prefill: SangatDetail | null;
}) {
  const router = useRouter();
  const { centre, centreId } = useCentre();
  const register = useRegisterSevadar();
  const {
    data: languageCatalog = [],
    isLoading: languagesLoading,
    isError: languagesError,
  } = useLanguageCatalog();
  const { data: certCatalog = [] } = useCertTypeCatalog(centreId);

  // "Create sevadar" launched from a sangat profile pre-fills from that person
  // and links new sevadar to them (no duplicate sangat row).
  const prefillName = prefill
    ? [prefill.first_name, prefill.last_name].filter(Boolean).join(" ")
    : "";

  const [form, setForm] = React.useState<SevadarRegister>(() =>
    initialRegisterForm(prefill),
  );
  const [langIds, setLangIds] = React.useState<string[]>([]);
  const [certs, setCerts] = React.useState<CertRow[]>([]);
  const [contacts, setContacts] = React.useState<ContactRow[]>([]);
  const [submitError, setSubmitError] = React.useState<string | null>(null);
  const [duplicateCandidate, setDuplicateCandidate] =
    React.useState<DuplicateCandidate | null>(null);
  const [duplicateCandidates, setDuplicateCandidates] = React.useState<
    DuplicateCandidate[]
  >([]);
  const [duplicateConflict, setDuplicateConflict] = React.useState<
    string | null
  >(null);
  const [pendingRegistration, setPendingRegistration] =
    React.useState<SevadarRegister | null>(null);

  // Under-14 emphasis: a parent/guardian contact is expected.
  const age =
    form.birth_year != null
      ? Number(getTodayIsoDate(centre?.timezone).slice(0, 4)) - form.birth_year
      : null;
  const isUnder14 = age != null && age < 14;

  const set = (k: keyof SevadarRegister, v: string | number | boolean | null) =>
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

  const canSave =
    !!centreId &&
    !!(form.first_name ?? "").trim() &&
    (!!sangatId || !!(form.suburb ?? "").trim());

  const onSave = () => {
    setSubmitError(null);
    setDuplicateConflict(null);
    if (!centreId) return toast.error("Select a centre first");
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
    const payload: SevadarRegister = {
      ...form,
      title: form.title || null,
      sangat_id: sangatId ?? undefined,
      centre_id: centreId,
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
    setPendingRegistration(payload);
    register.mutate(payload, {
      onSuccess: (data) => {
        toast.success(
          data.status === "Active"
            ? "Application complete — Sevadar is Active"
            : "Sevadar created as Pipeline",
        );
        router.push(`/sevadars/${data.id}`);
      },
      onError: (err: unknown) => {
        const detail = duplicateReviewDetail(err);
        if (detail?.code === "DUPLICATE_REVIEW_REQUIRED") {
          setDuplicateCandidates(detail.candidates);
          setDuplicateCandidate(detail.candidates[0] ?? null);
          setDuplicateConflict(null);
          return;
        }
        const message =
          registrationErrorMessage(err) ??
          "Could not create sevadar. Check the required fields and try again.";
        setSubmitError(message);
        toast.error(message);
      },
    });
  };

  const confirmDuplicateReview = (review: DuplicateReviewInput) => {
    if (!pendingRegistration) return;
    const nextPayload: SevadarRegister = {
      ...pendingRegistration,
      duplicate_action: review.action,
      duplicate_candidate_id: review.result_sangat_id,
      duplicate_score: review.score,
      duplicate_field_decisions: review.field_decisions,
    };
    register.mutate(nextPayload, {
      onSuccess: (data) => {
        setDuplicateCandidate(null);
        setDuplicateConflict(null);
        toast.success(
          data.status === "Active"
            ? "Application complete — Sevadar is Active"
            : "Sevadar created as Pipeline",
        );
        router.push(`/sevadars/${data.id}`);
      },
      onError: (err: unknown) => {
        setDuplicateConflict(
          registrationErrorMessage(err) ??
            "The candidate changed. Review the current comparison.",
        );
      },
    });
  };

  return (
    <div className="page fade-in field-sheet field-sheet-form">
      <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
        <Link
          className="btn btn-ghost btn-sm"
          href={sangatId ? `/sangat/${sangatId}` : "/sevadars"}
        >
          <Icon name="chevLeft" style={{ width: 15, height: 15 }} />{" "}
          {sangatId ? "Back to sangat" : "All sevadars"}
        </Link>
      </div>

      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"}</div>
          <h1 className="title">
            {sangatId && prefillName
              ? `Register ${prefillName} as a sevadar`
              : "Add sevadar"}
          </h1>
          <p className="subtitle">
            {sangatId
              ? "This existing sangat person's details are pre-filled — complete sevadar details below."
              : "Creates a new sangat person and registers them as a sevadar."}
          </p>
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
            <SuburbInput
              value={form.suburb ?? ""}
              onChange={(v) => set("suburb", v)}
              state={centre?.state}
              style={inputStyle}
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

        <div className="task8-form-grid">
          <Toggle
            label="Induction completed"
            checked={!!form.induction_completed}
            onChange={(v) => set("induction_completed", v)}
            style={{ width: "100%" }}
          />
        </div>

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
        {languagesLoading ? (
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            Loading languages…
          </p>
        ) : languagesError ? (
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            Could not load languages. Refresh and try again.
          </p>
        ) : languageCatalog.length === 0 ? (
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
          Each row records a certificate type, its reference number, and expiry.
        </p>

        {certs.length === 0 ? (
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            No certificates yet. Use “Add certificate” to record one.
          </p>
        ) : (
          <div className="col" style={{ gap: 12 }}>
            {certs.map((row) => (
              <div key={row.key} className="task8-repeatable-grid">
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

      {/* 7. Emergency contacts */}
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

      <DuplicateReviewDialog
        open={duplicateCandidate !== null}
        candidate={duplicateCandidate}
        candidates={duplicateCandidates}
        submitted={{
          first_name: form.first_name,
          last_name: form.last_name,
          mobile: form.mobile,
          email: form.email,
          suburb: form.suburb,
          emergency_contacts: contacts
            .filter((row) => row.name.trim())
            .map((row) => ({
              name: row.name.trim(),
              phone: row.phone.trim() || null,
              relationship: row.relationship || null,
              is_primary: row.is_primary,
            })),
        }}
        centreId={centreId || ""}
        onOpenChange={(open) => {
          if (!open) {
            setDuplicateCandidate(null);
            setDuplicateConflict(null);
          }
        }}
        onConfirm={confirmDuplicateReview}
        submitting={register.isPending}
        conflictMessage={duplicateConflict}
      />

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
        <Link className="btn btn-ghost" href="/sevadars">
          Cancel
        </Link>
        <button
          className="btn btn-primary"
          disabled={!canSave || register.isPending}
          onClick={onSave}
        >
          <Icon name="plus" />{" "}
          {register.isPending ? "Creating…" : "Create sevadar"}
        </button>
      </div>
    </div>
  );
}
