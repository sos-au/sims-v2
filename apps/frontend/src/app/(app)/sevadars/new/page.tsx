"use client";

/**
 * Add sevadar — FULL PAGE form. Creates a new sangat person + sevadar in one step,
 * scoped to the current centre, then opens the new profile.
 *
 * At full parity with the Edit form — every editable part of the profile is
 * captured here, just starting blank (no seeding):
 *  - Personal details (incl. suburb)
 *  - Sevadar details (status, initiation, induction, occupations, comments)
 *  - Parent and other emergency contacts (normalised to emergency contacts)
 *  - Languages       (multi-select controls, sent as language_ids)
 *  - Certificates    (repeatable rows, sent as {certificate_type_id, id_number, expiry_date})
 */
import * as React from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { SevadarContactFields } from "@/components/sevadars/sevadar-contact-fields";
import { LanguageSelector } from "@/components/sevadars/language-selector";
import { DuplicateReviewDialog } from "@/components/sangat/duplicate-review-dialog";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { BirthYearSelect } from "@/components/birth-year-select";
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
import { useFamilies, useSangat } from "@/lib/sangat-api";
import { familyOptionLabel } from "@/lib/family-utils";
import { registrationErrorMessage } from "@/lib/sevadar-registration-api";
import type { FamilyItem, SangatDetail } from "@/lib/api-types";
import type { Gender, Title } from "@/lib/api-types";
import type { UserFeedbackError } from "@/lib/api-error";
import {
  buildEmergencyContactPayload,
  hasContactContent,
  newContactRow,
  parentContactError,
  type ContactRow,
} from "@/lib/sevadar-contact-utils";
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
const FAMILY_OPTION_LIMIT = 50;
type FamilyMode = "existing" | "new";

/** One editable certificate row in local form state. */
interface CertRow {
  key: string;
  certificate_type_id: string;
  id_number: string;
  expiry_date: string;
  comment: string;
  manually_verified: boolean;
}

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
    preferred_name: prefill?.preferred_name ?? "",
    last_name: prefill?.last_name ?? "",
    gender: (prefill?.gender ?? "") as Gender,
    mobile: prefill?.mobile ?? "",
    alt_phone: prefill?.alt_phone ?? "",
    email: "",
    suburb: prefill?.suburb ?? "",
    birth_year: null,
    is_initiated: false,
    induction_completed: false,
    induction_completed_at: null,
    on_waitlist: false,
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
  const { centre: activeCentre, centreId: activeCentreId } = useCentre();

  // A record is created at the centre selected in the header, or at the
  // centre of the sangat person this was launched from. Moving someone
  // afterwards is the edit screen's job, so no picker is offered here.
  const centreId = activeCentreId;
  const centre = activeCentre;
  const register = useRegisterSevadar();
  const {
    data: languageCatalog = [],
    isLoading: languagesLoading,
    isError: languagesError,
  } = useLanguageCatalog();
  const { data: certCatalog = [] } = useCertTypeCatalog(centreId);
  const [familySearchInput, setFamilySearchInput] = React.useState("");
  const [familySearch, setFamilySearch] = React.useState("");
  const [familyMode, setFamilyMode] = React.useState<FamilyMode>("new");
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

  const {
    data: families = [],
    isFetching: familyLookupFetching,
    isError: familyLookupError,
    refetch: retryFamilyLookup,
  } = useFamilies({
    centreId: sangatId ? null : centreId,
    search: familySearch,
    limit: FAMILY_OPTION_LIMIT,
  });
  const familyOptions =
    selectedFamily &&
    selectedFamily.centre_id === centreId &&
    !families.some((family) => family.id === selectedFamily.id)
      ? [selectedFamily, ...families]
      : families;
  const selectedFamilyForCentre =
    selectedFamily?.centre_id === centreId ? selectedFamily : null;
  const currentFamilyMode: FamilyMode =
    familyMode === "existing" && selectedFamilyForCentre ? "existing" : "new";
  const currentFamilyId =
    selectedFamilyForCentre && familyId === selectedFamilyForCentre.id
      ? familyId
      : "";
  const familyLookupPending =
    !sangatId &&
    (familySearchInput.trim() !== familySearch || familyLookupFetching);
  const familySelectDisabled = !!familyLookupError || familyLookupPending;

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
  const [parentContacts, setParentContacts] = React.useState<ContactRow[]>(
    () => [newContactRow("PARENT"), newContactRow("PARENT")],
  );
  const [otherContacts, setOtherContacts] = React.useState<ContactRow[]>([]);
  const [submitError, setSubmitError] =
    React.useState<UserFeedbackError | null>(null);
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

  const age =
    form.birth_year != null
      ? Number(getTodayIsoDate().slice(0, 4)) - form.birth_year
      : null;
  const isUnder14 = age != null && age < 14;
  const parentRequired = isUnder14 && form.status === "Active";
  const showParentContacts =
    isUnder14 || parentContacts.some((row) => hasContactContent(row));

  const set = (k: keyof SevadarRegister, v: string | number | boolean | null) =>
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
  const familySelectionReady =
    !!sangatId ||
    (currentFamilyMode === "existing"
      ? !!currentFamilyId && !familyLookupError
      : !!(form.suburb ?? "").trim());
  const canSave =
    !!centreId &&
    !!(form.first_name ?? "").trim() &&
    !!(form.last_name ?? "").trim() &&
    !!form.gender &&
    familySelectionReady;

  const onSave = () => {
    setSubmitError(null);
    setDuplicateConflict(null);
    if (!centreId) return feedback.error("Select a centre first");
    // Always required: the sangat person cannot be stored without these.
    if (!(form.first_name ?? "").trim())
      return feedback.error("First name is required");

    const parentError = parentContacts
      .map((row, index) =>
        parentContactError(row, parentRequired && index === 0, index + 1),
      )
      .find(Boolean);
    if (parentError) return feedback.error(parentError);
    if (otherContacts.some((row) => !row.name.trim() && row.phone.trim())) {
      return feedback.error("Enter a name for each other emergency contact.");
    }

    if (!(form.last_name ?? "").trim())
      return feedback.error("Family name is required");
    if (!form.gender) return feedback.error("Gender is required");
    if (!form.status) return feedback.error("Status is required");
    if (!sangatId) {
      if (currentFamilyMode === "existing") {
        if (familyLookupError)
          return feedback.error(
            "Existing family lookup unavailable. Retry before selecting a family.",
          );
        if (!currentFamilyId)
          return feedback.error("Select an existing family.");
      } else if (!(form.suburb ?? "").trim()) {
        return feedback.error("Suburb is required for a new family.");
      }
    }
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
    const payload: SevadarRegister = {
      ...form,
      ...(sangatId || currentFamilyMode === "new"
        ? { suburb: form.suburb }
        : { suburb: undefined }),
      ...(!sangatId && currentFamilyMode === "existing"
        ? { family_id: currentFamilyId }
        : { family_id: undefined }),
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
          comment: r.comment.trim() || null,
          review_status: "SIGHTED" as const,
          manually_verified: r.manually_verified,
        })),
      emergency_contacts: buildEmergencyContactPayload([
        ...parentContacts,
        ...otherContacts,
      ]),
    };
    setPendingRegistration(payload);
    register.mutate(payload, {
      onSuccess: (data) => {
        feedback.success(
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
        const normalized = feedback.errorFrom(err, {
          title: "Could not create sevadar",
          description:
            registrationErrorMessage(err) ??
            "Check the required fields and try again.",
        });
        setSubmitError(normalized);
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
        feedback.success(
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
        </div>
      </div>
      {/* 2. Parent and other emergency contacts */}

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
              disabled={!!form.on_waitlist}
              onChange={(e) => set("status", e.target.value)}
            >
              <option value="Active">Active</option>
              <option value="Cancelled">Cancelled</option>
              <option value="On Break">On Break</option>
              <option value="Pipeline">Pipeline</option>
              <option value="Closed">Closed</option>
              <option value="Blocked">Blocked</option>
            </select>
            {form.on_waitlist && (
              <p className="faint" style={{ fontSize: 12, marginTop: 4 }}>
                Held at Pipeline while they are on the seva waitlist.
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

        <div className="task8-form-grid" style={{ marginTop: 16 }}>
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
              // A new sevadar has no seva yet, so the waitlist always lands
              // them on Pipeline; show that rather than a status the save
              // would discard.
              if (v) set("status", "Pipeline");
            }}
            style={{ width: "100%" }}
          />
          <p className="faint" style={{ fontSize: 12.5, marginTop: 6 }}>
            Places them on the Satsang seva waitlist, which creates them as
            Pipeline.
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
          isLoading={languagesLoading}
          isError={languagesError}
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
          emergency_contacts: buildEmergencyContactPayload([
            ...parentContacts,
            ...otherContacts,
          ]),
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

      {/* 6. Household */}
      {!sangatId ? (
        <div className="card card-pad" style={{ marginBottom: 16 }}>
          <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
            Household
          </h2>
          <p className="faint" style={{ fontSize: 13, margin: "0 0 14px" }}>
            Join an existing family or create a new one-person family.
          </p>
          <div className="task8-form-grid">
            <Field label="Find existing family">
              <input
                style={inputStyle}
                maxLength={100}
                aria-label="Find existing family"
                value={familySearchInput}
                onChange={(e) => {
                  setFamilySearchInput(e.target.value);
                  if (currentFamilyMode === "existing") {
                    setFamilyMode("new");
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
                value={
                  currentFamilyMode === "new" ? "__new__" : currentFamilyId
                }
                onChange={(e) => {
                  if (e.target.value === "__new__") {
                    setFamilyMode("new");
                    setFamilyId("");
                    setSelectedFamily(null);
                  } else {
                    const family = familyOptions.find(
                      (item) => item.id === e.target.value,
                    );
                    setFamilyMode("existing");
                    setFamilyId(e.target.value);
                    setSelectedFamily(family ?? null);
                    setFamilySearchInput("");
                    setFamilySearch("");
                  }
                }}
              >
                <option value="__new__">Create new one-person family…</option>
                <option value="" disabled={currentFamilyMode === "existing"}>
                  Select an existing family…
                </option>
                {familyOptions.map((family) => (
                  <option key={family.id} value={family.id}>
                    {familyOptionLabel(family)}
                  </option>
                ))}
              </select>
            </Field>
          </div>
          {!familyLookupError && familySearch ? (
            <p className="faint" style={{ fontSize: 12.5, margin: "10px 0 0" }}>
              {familyLookupPending
                ? "Searching families…"
                : `${families.length} famil${families.length === 1 ? "y" : "ies"} match — pick one above`}
            </p>
          ) : null}
          {familyLookupError ? (
            <div
              className="row"
              style={{ gap: 10, alignItems: "center", marginTop: 10 }}
            >
              <p className="faint" style={{ fontSize: 12.5, margin: 0 }}>
                Existing family lookup unavailable. Retry before selecting an
                existing family.
              </p>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => void retryFamilyLookup()}
              >
                Retry lookup
              </button>
            </div>
          ) : null}
          {!familyLookupError && families.length >= FAMILY_OPTION_LIMIT ? (
            <p className="faint" style={{ fontSize: 12.5, margin: "10px 0 0" }}>
              Showing first {FAMILY_OPTION_LIMIT} families. Refine search for
              more.
            </p>
          ) : null}
          {currentFamilyMode === "new" ? (
            <div style={{ marginTop: 14 }}>
              <Field label="Suburb" required>
                <SuburbInput
                  value={form.suburb ?? ""}
                  onChange={(v) => set("suburb", v)}
                  state={centre?.state}
                  required
                  placeholder="Select a suburb"
                  style={inputStyle}
                  inline
                />
              </Field>
            </div>
          ) : (
            <div style={{ marginTop: 14 }}>
              <div
                className="faint"
                style={{ fontSize: 12.5, marginBottom: 4 }}
              >
                Suburb
              </div>
              <div
                style={{
                  ...inputStyle,
                  background: "var(--paper-2)",
                  minHeight: 40,
                }}
                aria-label="Selected family suburb"
              >
                {selectedFamily?.suburb || "No suburb recorded"}
              </div>
            </div>
          )}
        </div>
      ) : null}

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
