"use client";

/**
 * Edit sevadar — FULL PAGE form (per the design rule: edit forms are pages,
 * not drawers). Loads current values, PATCHes the changed fields, returns to
 * the profile on save.
 *
 * Covers every editable part of the profile:
 *  - Personal details (household suburb is shown read-only: it belongs to
 *    the family, not the person)
 *  - Sevadar details (occupations, status, initiation, induction, comments)
 *  - Parent and other emergency contacts (normalised to emergency contacts)
 *  - Languages       (multi-select controls, sent as language_ids)
 *  - Certificates    (repeatable rows, sent with review state)
 */
import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { SevadarContactFields } from "@/components/sevadars/sevadar-contact-fields";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { BirthYearSelect } from "@/components/birth-year-select";
import { LanguageSelector } from "@/components/sevadars/language-selector";
import { useCentre } from "@/components/centre-context";
import {
  useSevadar,
  useUpdateSevadar,
  useLanguageCatalog,
  type CatalogItem,
  useCertTypeCatalog,
  type LanguageCatalogItem,
  type SevadarUpdate,
} from "@/lib/people-api";
import { useFamilies } from "@/lib/sangat-api";
import { familyOptionLabel } from "@/lib/family-utils";
import type {
  ContactPreference,
  FamilyItem,
  Gender,
  SevadarDetail,
  Title,
} from "@/lib/api-types";
import {
  buildEmergencyContactPayload,
  hasContactContent,
  newContactRow,
  parentContactError,
  splitParentContacts,
  type ContactRow,
} from "@/lib/sevadar-contact-utils";
import { fileUrl } from "@/lib/api";
import { useUploadCertificateEvidence } from "@/lib/certificate-evidence-api";
import { getTodayIsoDate } from "@/lib/utils";
import type { UserFeedbackError } from "@/lib/api-error";

const FAMILY_OPTION_LIMIT = 50;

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

const readOnlyInputStyle: React.CSSProperties = {
  ...inputStyle,
  background: "var(--paper-2)",
  color: "var(--ink-faint)",
  border: "1px solid var(--line)",
  cursor: "default",
  opacity: 0.9,
};

/** One editable certificate row in local form state. */
interface CertRow {
  key: string;
  certificate_type_id: string;
  id_number: string;
  expiry_date: string;
  comment: string;
  manually_verified: boolean;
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
    comment: "",
    manually_verified: false,
    file: null,
    existing_file_id: null,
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
      <span style={{ fontSize: 13, fontWeight: 700, color: "var(--ink-soft)" }}>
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
        // Contains the visually hidden checkbox below. Without it the absolute
        // input resolves against an ancestor, and focusing it on click makes
        // the browser scroll that position into view — which jumped the page
        // hundreds of pixels into empty space.
        position: "relative",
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
      languageError={languageQuery.isError}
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
    preferred_name: sevadar.preferred_name ?? "",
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
    is_initiated: sevadar.is_initiated ?? false,
    induction_completed: sevadar.induction_completed ?? false,
    induction_completed_at: sevadar.induction_completed_at ?? null,
    on_waitlist: sevadar.on_waitlist ?? false,
    current_occupation: sevadar.current_occupation ?? "",
    relevant_experience_yrs: sevadar.relevant_experience_yrs ?? null,
    general_comments: sevadar.general_comments ?? "",
  };
}

function resolveLanguageIds(
  sevadar: SevadarDetail,
  languageCatalog: LanguageCatalogItem[],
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
    comment: c.comment ?? "",
    manually_verified: Boolean(c.manually_verified),
    existing_file_id: c.has_evidence ? (c.file_id ?? null) : null,
  }));
}

function sevadarContactRows(sevadar: SevadarDetail): {
  parentContacts: ContactRow[];
  otherContacts: ContactRow[];
} {
  return splitParentContacts(sevadar.emergency_contacts ?? []);
}
function EditSevadarForm({
  certCatalog,
  languageCatalog,
  languageError,
  sevadar: s,
  sevadarId,
}: {
  certCatalog: CatalogItem[];
  languageCatalog: LanguageCatalogItem[];
  languageError: boolean;
  sevadar: SevadarDetail;
  sevadarId: string;
}) {
  const router = useRouter();
  const { centre, centres = [] } = useCentre();
  const [changeCentre, setChangeCentre] = React.useState(false);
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
  const [parentContacts, setParentContacts] = React.useState<ContactRow[]>(
    () => sevadarContactRows(s).parentContacts,
  );
  const [otherContacts, setOtherContacts] = React.useState<ContactRow[]>(
    () => sevadarContactRows(s).otherContacts,
  );
  const [submitError, setSubmitError] =
    React.useState<UserFeedbackError | null>(null);
  const [statusError, setStatusError] = React.useState<string | null>(null);
  const languageUnavailable = languageError || languageCatalog.length === 0;

  const [changeFamily, setChangeFamily] = React.useState(false);
  const [familySearchInput, setFamilySearchInput] = React.useState("");
  const [familySearch, setFamilySearch] = React.useState("");
  const [familyId, setFamilyId] = React.useState("");
  const [selectedFamily, setSelectedFamily] = React.useState<FamilyItem | null>(
    null,
  );

  React.useEffect(() => {
    const timer = window.setTimeout(
      () => setFamilySearch(familySearchInput.trim()),
      250,
    );
    return () => window.clearTimeout(timer);
  }, [familySearchInput]);

  const effectiveCentreId = (changeCentre ? form.centre_id : s.centre_id) ?? "";
  const {
    data: families = [],
    isFetching: familyLookupFetching,
    isError: familyLookupError,
    refetch: retryFamilyLookup,
  } = useFamilies({
    centreId: changeFamily ? effectiveCentreId : null,
    search: familySearch,
    limit: FAMILY_OPTION_LIMIT,
  });
  const familyOptions =
    selectedFamily &&
    selectedFamily.centre_id === effectiveCentreId &&
    !families.some((f) => f.id === selectedFamily.id)
      ? [selectedFamily, ...families]
      : families;
  const familyLookupPending =
    changeFamily &&
    (familySearchInput.trim() !== familySearch || familyLookupFetching);
  const familySelectDisabled = !!familyLookupError || familyLookupPending;

  const age =
    form.birth_year != null
      ? Number(getTodayIsoDate().slice(0, 4)) - form.birth_year
      : null;
  const isUnder14 = age != null && age < 14;
  // Joining the waitlist converts a sevadar with no active seva to Pipeline,
  // so the status the form could otherwise submit would be discarded.
  const waitlistForcesPipeline = !!form.on_waitlist && !s.current_seva;
  const parentRequired = isUnder14 && form.status === "Active";
  const showParentContacts =
    isUnder14 || parentContacts.some((row) => hasContactContent(row));

  const set = (k: keyof SevadarUpdate, v: string | number | boolean | null) =>
    setForm((f) => ({ ...f, [k]: v }));

  const setCert = (key: string, patch: Partial<CertRow>) =>
    setCerts((cur) => cur.map((r) => (r.key === key ? { ...r, ...patch } : r)));

  const addCert = () => setCerts((cur) => [...cur, blankCertRow()]);

  const removeCert = (key: string) =>
    setCerts((cur) => cur.filter((r) => r.key !== key));

  const setParentContact = (key: string, patch: Partial<ContactRow>) =>
    setParentContacts((cur) =>
      cur.map((row) => (row.key === key ? { ...row, ...patch } : row)),
    );

  const setOtherContact = (key: string, patch: Partial<ContactRow>) =>
    setOtherContacts((cur) =>
      cur.map((row) => (row.key === key ? { ...row, ...patch } : row)),
    );

  const addOtherContact = () =>
    setOtherContacts((cur) => [...cur, newContactRow()]);

  const removeOtherContact = (key: string) =>
    setOtherContacts((cur) => cur.filter((row) => row.key !== key));
  const onSave = async () => {
    setSubmitError(null);
    setStatusError(null);
    if (languageUnavailable) {
      return feedback.error(
        "Languages could not be loaded. Refresh and try again.",
      );
    }
    const parentError = parentContacts
      .map((row, index) =>
        parentContactError(row, parentRequired && index === 0, index + 1),
      )
      .find(Boolean);
    if (parentError) return feedback.error(parentError);
    if (otherContacts.some((row) => !row.name.trim() && row.phone.trim())) {
      return feedback.error("Enter a name for each other emergency contact.");
    }
    if (!(form.first_name ?? "").trim())
      return feedback.error("First name is required");
    if (!(form.last_name ?? "").trim())
      return feedback.error("Family name is required");
    if (!form.gender) return feedback.error("Gender is required");
    if (!form.status) return feedback.error("Status is required");
    // The rest complete a full application and are only demanded for Active;
    // a Pipeline or Blocked record may legitimately leave them blank.
    if (form.status === "Active") {
      if (!form.title) return feedback.error("Title is required to activate");
      if (form.birth_year == null)
        return feedback.error("Birth year is required to activate");
      if (!(form.mobile ?? "").trim())
        return feedback.error("Mobile is required to activate");
      if (!(form.email ?? "").trim())
        return feedback.error("Email is required to activate");
      if (!(form.current_occupation ?? "").trim())
        return feedback.error("Current occupation is required to activate");
    }
    const payload: SevadarUpdate = {
      ...form,
      suburb: undefined,
      family_id: changeFamily && familyId ? familyId : undefined,
      title: form.title || null,
      language_ids: langIds,
      certificates: certs
        .filter((r) => r.certificate_type_id)
        .map((r) => ({
          certificate_type_id: r.certificate_type_id,
          id_number: r.id_number.trim() || null,
          expiry_date: r.expiry_date || null,
          comment: r.comment.trim() || null,
          review_status: "SIGHTED" as const,
          manually_verified: r.manually_verified,
        })),
      emergency_contacts: buildEmergencyContactPayload([
        ...parentContacts,
        ...otherContacts,
      ]),
    };
    let saved: SevadarDetail;
    try {
      saved = await update.mutateAsync(payload);
    } catch (error) {
      const normalized = feedback.errorFrom(error, {
        title: "Could not save changes",
        description: "Check the required fields and try again.",
      });
      setSubmitError(normalized);
      if (payload.status !== s.status) setStatusError(normalized.description);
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
      const evidenceError: UserFeedbackError = {
        title: "Evidence upload incomplete",
        description: message,
        retryable: true,
        action: "retry",
      };
      setSubmitError(evidenceError);
      feedback.error({ title: evidenceError.title, description: message });
      return;
    }

    feedback.success(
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
        <InlineFeedback
          variant="error"
          title={submitError.title}
          description={submitError.description}
          fieldErrors={submitError.fieldErrors}
          action={{ label: "Try again", onClick: () => void onSave() }}
        />
      )}

      {/* 1. Personal details */}
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
          Personal details
        </h2>
        <p className="faint" style={{ fontSize: 13, margin: "0 0 14px" }}>
          First name, family name and gender are always required. Fields marked
          * complete an Active application; a Pipeline record may leave those
          fields blank.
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
          <Field label="Preferred name">
            <input
              style={inputStyle}
              value={form.preferred_name ?? ""}
              maxLength={100}
              placeholder="What they are called, if different"
              onChange={(e) => set("preferred_name", e.target.value)}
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
          <Field label="Birth year" required>
            <BirthYearSelect
              style={inputStyle}
              value={form.birth_year}
              onChange={(birthYear) => set("birth_year", birthYear)}
            />
          </Field>
          <Field label="Household suburb">
            <input
              className="input-readonly"
              style={readOnlyInputStyle}
              value={form.suburb ?? ""}
              readOnly
              tabIndex={-1}
              aria-label="Household suburb"
            />
          </Field>
          <Field label="Postcode">
            <input
              className="input-readonly"
              style={readOnlyInputStyle}
              value={s.postcode ?? ""}
              readOnly
              tabIndex={-1}
              aria-label="Postcode"
            />
          </Field>
          <div>
            <Field label="Centre">
              {changeCentre ? (
                <select
                  style={inputStyle}
                  value={form.centre_id ?? s.centre_id ?? ""}
                  onChange={(e) => set("centre_id", e.target.value)}
                >
                  {centres.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  readOnly
                  tabIndex={-1}
                  style={{ ...inputStyle, background: "var(--paper-2)" }}
                  value={
                    centres.find((item) => item.id === s.centre_id)?.name ??
                    centre?.name ??
                    ""
                  }
                />
              )}
            </Field>
            <label
              className="row"
              style={{
                gap: 6,
                alignItems: "center",
                marginTop: 6,
                fontSize: 12.5,
              }}
            >
              <input
                type="checkbox"
                checked={changeCentre}
                onChange={(e) => {
                  setChangeCentre(e.target.checked);
                  // Cleared rather than removed: the move service treats a
                  // null destination as "no move".
                  set(
                    "centre_id",
                    e.target.checked ? (s.centre_id ?? null) : null,
                  );
                }}
              />
              <span className="faint">Change centre</span>
            </label>
          </div>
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
      {/* 2. Household */}
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
          Household
        </h2>
        <p className="faint" style={{ fontSize: 13, margin: "0 0 14px" }}>
          The sevadar&apos;s family determines their suburb. Change family to
          move them to a different household.
        </p>
        <div style={{ marginBottom: 10 }}>
          <div
            className="faint"
            style={{ fontSize: 12.5, fontWeight: 700, marginBottom: 4 }}
          >
            Current family
          </div>
          <div
            style={{
              ...inputStyle,
              background: "var(--paper-2)",
              minHeight: 40,
              color: "var(--ink-faint)",
              cursor: "default",
            }}
          >
            {s.family_label
              ? `${s.family_label} · ${s.suburb || "No suburb"}`
              : s.suburb || "No family assigned"}
          </div>
        </div>
        <label
          className="row"
          style={{
            gap: 6,
            alignItems: "center",
            fontSize: 12.5,
            marginBottom: changeFamily ? 14 : 0,
          }}
        >
          <input
            type="checkbox"
            checked={changeFamily}
            onChange={(e) => {
              setChangeFamily(e.target.checked);
              if (!e.target.checked) {
                setFamilyId("");
                setSelectedFamily(null);
                setFamilySearchInput("");
                setFamilySearch("");
              }
            }}
          />
          <span className="faint">Change family</span>
        </label>
        {changeFamily && (
          <>
            <div className="task8-form-grid">
              <Field label="Find family">
                <input
                  style={inputStyle}
                  maxLength={100}
                  aria-label="Find family"
                  value={familySearchInput}
                  onChange={(e) => {
                    setFamilySearchInput(e.target.value);
                    if (familyId) {
                      setFamilyId("");
                      setSelectedFamily(null);
                    }
                  }}
                  placeholder="Search suburb or member name"
                />
              </Field>
              <Field label="Family" required>
                <select
                  style={inputStyle}
                  aria-label="Family selection"
                  disabled={familySelectDisabled}
                  value={familyId}
                  onChange={(e) => {
                    const family = familyOptions.find(
                      (item) => item.id === e.target.value,
                    );
                    setFamilyId(e.target.value);
                    setSelectedFamily(family ?? null);
                    setFamilySearchInput("");
                    setFamilySearch("");
                  }}
                >
                  <option value="">Select a family…</option>
                  {familyOptions.map((family) => (
                    <option key={family.id} value={family.id}>
                      {familyOptionLabel(family)}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            {!familyLookupError && familySearch ? (
              <p
                className="faint"
                style={{ fontSize: 12.5, margin: "10px 0 0" }}
              >
                {familyLookupPending
                  ? "Searching families…"
                  : `${families.length} famil${families.length === 1 ? "y" : "ies"} match`}
              </p>
            ) : null}
            {familyLookupError ? (
              <div
                className="row"
                style={{ gap: 10, alignItems: "center", marginTop: 10 }}
              >
                <p className="faint" style={{ fontSize: 12.5, margin: 0 }}>
                  Family lookup unavailable.
                </p>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => void retryFamilyLookup()}
                >
                  Retry
                </button>
              </div>
            ) : null}
            {!familyLookupError && families.length >= FAMILY_OPTION_LIMIT ? (
              <p
                className="faint"
                style={{ fontSize: 12.5, margin: "10px 0 0" }}
              >
                Showing first {FAMILY_OPTION_LIMIT} families. Refine search for
                more.
              </p>
            ) : null}
            {selectedFamily && (
              <div style={{ marginTop: 14 }}>
                <div
                  className="faint"
                  style={{ fontSize: 12.5, marginBottom: 4 }}
                >
                  New suburb
                </div>
                <div
                  style={{
                    ...inputStyle,
                    background: "var(--paper-2)",
                    minHeight: 40,
                  }}
                  aria-label="Selected family suburb"
                >
                  {selectedFamily.suburb || "No suburb recorded"}
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {/* 3. Parent and other emergency contacts */}

      <SevadarContactFields
        parentContacts={parentContacts}
        otherContacts={otherContacts}
        showParentContacts={showParentContacts}
        parentRequired={parentRequired}
        onParentChange={setParentContact}
        onOtherChange={setOtherContact}
        onAddOther={addOtherContact}
        onRemoveOther={removeOtherContact}
      />
      {/* 3. Sevadar details */}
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
          <Field label="Status" required>
            <select
              style={inputStyle}
              value={form.status ?? "Pipeline"}
              disabled={waitlistForcesPipeline}
              onChange={(e) => set("status", e.target.value)}
              aria-invalid={statusError ? true : undefined}
              aria-describedby={
                statusError ? "sevadar-status-error" : undefined
              }
            >
              <option value="Active">Active</option>
              <option value="Cancelled">Cancelled</option>
              <option value="On Break">On Break</option>
              <option value="Pipeline">Pipeline</option>
              <option value="Closed">Closed</option>
              <option value="Blocked">Blocked</option>
            </select>
            {waitlistForcesPipeline && (
              <p className="faint" style={{ fontSize: 12, marginTop: 4 }}>
                Held at Pipeline while they are on the seva waitlist.
              </p>
            )}
            {statusError && (
              <p
                id="sevadar-status-error"
                role="alert"
                style={{
                  margin: 0,
                  color: "var(--danger)",
                  fontSize: 12,
                  lineHeight: 1.4,
                }}
              >
                {statusError}
              </p>
            )}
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
          {/* The toggle sits level with the date input beside it, which
              carries a label above itself. */}
          <div style={{ alignSelf: "end", width: "100%" }}>
            <Toggle
              label="Induction completed"
              checked={!!form.induction_completed}
              onChange={(v) => set("induction_completed", v)}
              style={{ width: "100%" }}
            />
          </div>
          {form.induction_completed && (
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
          )}
        </div>

        <div style={{ marginTop: 16 }}>
          <Toggle
            label="On the seva waitlist"
            checked={!!form.on_waitlist}
            onChange={(v) => {
              set("on_waitlist", v);
              if (v && !s.current_seva) set("status", "Pipeline");
            }}
            style={{ width: "100%" }}
          />
          <p className="faint" style={{ fontSize: 12.5, marginTop: 6 }}>
            Places them on the Satsang seva waitlist. Someone with no active
            seva is held at Pipeline; someone with active seva keeps their
            status.
          </p>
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

      {/* 4. Languages */}
      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
          Languages
        </h2>
        <p className="faint" style={{ fontSize: 12.5, margin: "0 0 14px" }}>
          Select every language this sevadar speaks.
        </p>
        <LanguageSelector
          languages={languageCatalog}
          selectedIds={langIds}
          onChange={setLangIds}
          isError={languageError}
        />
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
                <Field label="Comment">
                  <input
                    style={inputStyle}
                    maxLength={255}
                    placeholder="e.g. class or category"
                    value={row.comment}
                    onChange={(e) =>
                      setCert(row.key, { comment: e.target.value })
                    }
                  />
                </Field>
                <Field label="Verification status">
                  <select
                    style={inputStyle}
                    value={row.manually_verified ? "VERIFIED" : "NOT_VERIFIED"}
                    onChange={(e) =>
                      setCert(row.key, {
                        manually_verified: e.target.value === "VERIFIED",
                      })
                    }
                  >
                    <option value="NOT_VERIFIED">Not Verified</option>
                    <option value="VERIFIED">Verified</option>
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
                        : "Upload scan"}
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
          disabled={update.isPending || languageUnavailable}
          onClick={onSave}
        >
          <Icon name="check" /> {update.isPending ? "Saving…" : "Save changes"}
        </button>
      </div>
    </div>
  );
}
