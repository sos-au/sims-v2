"use client";

/**
 * Add sangat person — FULL PAGE form. Requires joining an existing family or
 * creating a household with suburb (Decision 031).
 */
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { feedback } from "@/lib/feedback";
import { useQueryClient } from "@tanstack/react-query";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { SuburbInput } from "@/components/suburb-input";
import { DuplicateReviewDialog } from "@/components/sangat/duplicate-review-dialog";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import {
  useCreateSangat,
  useFamilies,
  uploadFamilyPhoneTree,
  type SangatCreate,
} from "@/lib/sangat-api";
import {
  type DuplicateCandidate,
  type DuplicateReviewInput,
  useDuplicateCandidates,
} from "@/lib/duplicate-matching-api";
import { queryKeys } from "@/lib/query-keys";
import { getApiErrorDetail } from "@/lib/api-error";
import { familyOptionLabel } from "@/lib/family-utils";
import type {
  ContactPreference,
  FamilyItem,
  Gender,
  Title,
} from "@/lib/api-types";
import type { UserFeedbackError } from "@/lib/api-error";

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

type FamilyMode = "existing" | "new";
const FAMILY_OPTION_LIMIT = 50;
const PHONE_TREE_ACCEPT = ".pdf,.doc,.docx,.jpg,.jpeg,.png";

export default function AddSangatPage() {
  const router = useRouter();
  const {
    centre: activeCentre,
    centreId: activeCentreId,
    centres = [],
  } = useCentre();
  // The record is created at the centre selected in the header unless the
  // operator deliberately overrides it. Shadowing the context values here
  // means the family lookup, duplicate check and suburb list all follow the
  // chosen centre rather than the header one.
  const [changeCentre, setChangeCentre] = React.useState(false);
  const [centreOverride, setCentreOverride] = React.useState<string | null>(
    null,
  );
  const centreId = (changeCentre ? centreOverride : null) ?? activeCentreId;
  const centre =
    centres.find((item) => item.id === centreId) ?? activeCentre;
  const queryClient = useQueryClient();
  const [duplicateCandidate, setDuplicateCandidate] =
    React.useState<DuplicateCandidate | null>(null);
  const [duplicateCandidates, setDuplicateCandidates] = React.useState<
    DuplicateCandidate[]
  >([]);
  const [duplicateConflict, setDuplicateConflict] = React.useState<
    string | null
  >(null);
  const [pendingBody, setPendingBody] = React.useState<SangatCreate | null>(
    null,
  );
  const [submitError, setSubmitError] =
    React.useState<UserFeedbackError | null>(null);
  const create = useCreateSangat();
  const [pendingPhoneTree, setPendingPhoneTree] = React.useState<File | null>(
    null,
  );
  const phoneTreeInputRef = React.useRef<HTMLInputElement>(null);
  const [isUploadingPhoneTree, setIsUploadingPhoneTree] = React.useState(false);
  const [familySearchInput, setFamilySearchInput] = React.useState("");
  const [familySearch, setFamilySearch] = React.useState("");
  const [selectedFamily, setSelectedFamily] = React.useState<FamilyItem | null>(
    null,
  );
  React.useEffect(() => {
    const timeout = window.setTimeout(() => {
      setFamilySearch(familySearchInput.trim());
    }, 250);
    return () => window.clearTimeout(timeout);
  }, [familySearchInput]);
  const {
    data: families = [],
    isFetching: familiesFetching,
    isError: familyLookupError,
    refetch: retryFamilyLookup,
  } = useFamilies({
    centreId,
    search: familySearch,
    limit: FAMILY_OPTION_LIMIT,
  });
  const familyLookupPending =
    familySearchInput.trim() !== familySearch || familiesFetching;
  const familyOptions =
    selectedFamily?.centre_id === centreId &&
    !families.some((family) => family.id === selectedFamily.id)
      ? [selectedFamily, ...families]
      : families;
  const familySelectDisabled =
    familyLookupError || (familyLookupPending && familyOptions.length === 0);

  type SangatCreateForm = Omit<
    SangatCreate,
    "family_id" | "family" | "waitlist" | "gender"
  > & {
    gender: Gender | null;
    waitlist: {
      on_waitlist: boolean;
      birth_year?: number | null;
      current_occupation?: string | null;
    };

    family_mode: FamilyMode;
    family_id: string;
    new_suburb: string;
  };
  const [form, setForm] = React.useState<SangatCreateForm>({
    centre_id: "",
    first_name: "",
    last_name: "",
    gender: null,
    mobile: "",
    alt_phone: "",
    waitlist: {
      on_waitlist: false,
      birth_year: null,
      current_occupation: "",
    },

    family_mode: "new",
    family_id: "",
    new_suburb: "",
  });

  const set = <K extends keyof typeof form>(k: K, v: (typeof form)[K]) =>
    setForm((f) => ({ ...f, [k]: v }));
  const setWaitlist = (patch: Partial<SangatCreateForm["waitlist"]>) =>
    setForm((f) => ({ ...f, waitlist: { ...f.waitlist, ...patch } }));

  const clearPendingPhoneTree = () => {
    setPendingPhoneTree(null);
    if (phoneTreeInputRef.current) {
      phoneTreeInputRef.current.value = "";
    }
  };

  const selectedFamilyForCentre =
    selectedFamily?.centre_id === centreId ? selectedFamily : null;
  const familyMode = selectedFamilyForCentre ? form.family_mode : "new";
  const familyId = selectedFamilyForCentre ? form.family_id : "";
  const duplicateLookup = React.useMemo(() => {
    if (!centreId) return null;
    const values = [
      form.first_name,
      form.last_name,
      form.mobile,
      selectedFamilyForCentre?.suburb ?? form.new_suburb,
    ]
      .map((value) => value?.trim())
      .filter(Boolean);
    if (!values.length) return null;
    return {
      centre_id: centreId,
      first_name: form.first_name,
      last_name: form.last_name,
      mobile: form.mobile,
      suburb: selectedFamilyForCentre?.suburb ?? form.new_suburb,
    };
  }, [
    centreId,
    form.first_name,
    form.last_name,
    form.mobile,
    form.new_suburb,
    selectedFamilyForCentre?.suburb,
  ]);

  const { data: liveDuplicateCandidates = [] } =
    useDuplicateCandidates(duplicateLookup);

  const canSave =
    !!centreId &&
    !!(form.first_name ?? "").trim() &&
    !!(form.last_name ?? "").trim() &&
    !!form.gender &&
    (!form.waitlist.on_waitlist ||
      (form.waitlist.birth_year != null &&
        !!form.waitlist.current_occupation?.trim())) &&
    (familyMode === "new"
      ? !!(form.new_suburb ?? "").trim()
      : !familyLookupError && !!familyId);

  const onSave = () => {
    setSubmitError(null);
    if (!centreId) return feedback.error("Select a centre first");
    if (familyMode === "existing" && familyLookupError)
      return feedback.error("Family lookup must recover before saving");
    if (!(form.first_name ?? "").trim())
      return feedback.error("First name is required");
    if (!(form.last_name ?? "").trim())
      return feedback.error("Family name is required");
    const gender = form.gender;
    if (!gender) return feedback.error("Gender is required");
    if (form.waitlist.on_waitlist && form.waitlist.birth_year == null)
      return feedback.error("Birth year is required for the seva waitlist");
    if (form.waitlist.on_waitlist && !form.waitlist.current_occupation?.trim())
      return feedback.error(
        "Current occupation is required for the seva waitlist",
      );
    if (familyMode === "existing" && !familyId)
      return feedback.error("Select an existing family");
    if (familyMode === "new" && !(form.new_suburb ?? "").trim())
      return feedback.error("Suburb is required for a new family");

    const body: SangatCreate = {
      centre_id: centreId,
      first_name: form.first_name,
      last_name: form.last_name,
      gender,
      mobile: form.mobile,
      alt_phone: form.alt_phone,
      title: form.title,
      middle_name: form.middle_name,
      contact_preference: form.contact_preference,
      comments: form.comments,
      duplicate_field_decisions: {},
      waitlist: form.waitlist.on_waitlist
        ? form.waitlist
        : { on_waitlist: false },
      ...(familyMode === "existing"
        ? { family_id: familyId }
        : { family: { suburb: form.new_suburb.trim() } }),
    };
    setPendingBody(body);
    create.mutate(body, {
      onSuccess: (data) => {
        if (pendingPhoneTree && data.family_id) {
          setIsUploadingPhoneTree(true);
          void uploadFamilyPhoneTree(data.family_id, pendingPhoneTree)
            .then(() => {
              queryClient.invalidateQueries({
                queryKey: queryKeys.familiesAll,
              });
              queryClient.invalidateQueries({
                queryKey: queryKeys.sangatAll,
              });
              queryClient.invalidateQueries({
                queryKey: queryKeys.sangats.all,
              });
              feedback.success("Sangat person and phone-tree form created");
            })
            .catch(() =>
              feedback.error("Person created, but phone-tree upload failed"),
            )
            .finally(() => {
              setIsUploadingPhoneTree(false);
              router.push(`/sangat/${data.id}`);
            });
          return;
        }
        feedback.success("Sangat person created");
        router.push(`/sangat/${data.id}`);
      },
      onError: (error: unknown) => {
        const detail = getApiErrorDetail(error);
        if (
          detail &&
          typeof detail === "object" &&
          "code" in detail &&
          (detail as { code?: string }).code === "DUPLICATE_REVIEW_REQUIRED"
        ) {
          const candidates =
            (detail as { candidates?: DuplicateCandidate[] }).candidates ?? [];
          setDuplicateCandidates(candidates);
          setDuplicateCandidate(candidates[0] ?? null);
          setDuplicateConflict(null);
          return;
        }
        const normalized = feedback.errorFrom(error, {
          title: "Could not create sangat person",
          description: "Check the fields and try again.",
        });
        setSubmitError(normalized);
      },
    });
  };
  const confirmDuplicateReview = (review: DuplicateReviewInput) => {
    if (!pendingBody) return;
    const nextBody = {
      ...pendingBody,
      duplicate_action: review.action,
      duplicate_candidate_id: review.result_sangat_id,
      duplicate_score: review.score,
      duplicate_field_decisions: review.field_decisions,
    } as SangatCreate;
    setDuplicateCandidate(null);
    create.mutate(nextBody, {
      onSuccess: (data) => router.push(`/sangat/${data.id}`),
      onError: () => {
        setDuplicateConflict(
          "The candidate changed. Review the current comparison.",
        );
      },
    });
  };

  return (
    <div className="page fade-in field-sheet field-sheet-form">
      <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
        <Link className="btn btn-ghost btn-sm" href="/sangat">
          <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> Sangat
        </Link>
      </div>

      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"}</div>
          <h1 className="title">Add sangat person</h1>
          <p className="subtitle">
            Create a person and assign them to a household. Suburb belongs to
            the family.
          </p>
        </div>
        <button
          className="btn btn-primary"
          disabled={!canSave || create.isPending || isUploadingPhoneTree}
          onClick={onSave}
        >
          <Icon name="check" />
          {isUploadingPhoneTree
            ? "Uploading form…"
            : create.isPending
              ? "Saving…"
              : "Save"}
        </button>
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
          maxWidth: 720,
        }}
      >
        <Icon name="warning" style={{ width: 15, height: 15, flexShrink: 0 }} />
        Matching centre, name and mobile blocks duplicate creation on save.
      </div>

      {liveDuplicateCandidates.length > 0 && (
        <div
          role="status"
          className="card col"
          style={{
            gap: 8,
            padding: "12px 14px",
            marginBottom: 14,
            maxWidth: 720,
          }}
        >
          <strong>Live duplicate matches</strong>
          <span style={{ fontSize: 12.5, color: "var(--ink-soft)" }}>
            Review these possible matches before saving.
          </span>
          {liveDuplicateCandidates.map((item) => (
            <div
              key={item.candidate_id}
              className="row"
              style={{ justifyContent: "space-between" }}
            >
              <span>
                {[item.first_name, item.last_name].filter(Boolean).join(" ") ||
                  "Candidate"}
                {" — "}
                {item.centre_name || item.centre_id || "Centre"}
              </span>
              <strong>{item.score}/100</strong>
            </div>
          ))}
        </div>
      )}

      <div
        className="card col"
        style={{ gap: 18, padding: 22, maxWidth: 720, marginTop: 8 }}
      >
        <div className="task8-form-grid">
          <Field label="Title">
            <select
              style={inputStyle}
              value={form.title ?? ""}
              onChange={(e) =>
                set("title", (e.target.value || undefined) as Title | undefined)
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
              onChange={(e) =>
                set("gender", (e.target.value || null) as Gender | null)
              }
            >
              <option value="">—</option>
              <option value="MALE">Male</option>
              <option value="FEMALE">Female</option>
            </select>
          </Field>
        </div>

        <div className="row" style={{ gap: 14, flexWrap: "wrap" }}>
          <div style={{ flex: "1 1 200px" }}>
            <Field label="Mobile">
              <input
                style={inputStyle}
                value={form.mobile ?? ""}
                onChange={(e) => set("mobile", e.target.value)}
              />
            </Field>
          </div>
          <div style={{ flex: "1 1 200px" }}>
            <Field label="Alternative phone">
              <input
                style={inputStyle}
                value={form.alt_phone ?? ""}
                onChange={(e) => set("alt_phone", e.target.value)}
              />
            </Field>
          </div>
        </div>

        <div className="row" style={{ gap: 14, flexWrap: "wrap" }}>
          <div style={{ flex: "1 1 200px" }}>
            <Field label="Centre">
              {changeCentre ? (
                <select
                  style={inputStyle}
                  value={centreId ?? ""}
                  onChange={(e) => setCentreOverride(e.target.value)}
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
                  value={centre?.name ?? ""}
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
                  setCentreOverride(e.target.checked ? activeCentreId : null);
                }}
              />
              <span className="faint">Change centre</span>
            </label>
          </div>
        </div>

        <Field label="Contact preference">
          <select
            style={inputStyle}
            value={form.contact_preference ?? ""}
            onChange={(e) =>
              set(
                "contact_preference",
                (e.target.value || undefined) as ContactPreference | undefined,
              )
            }
          >
            <option value="">Unspecified</option>
            <option value="YES">Yes</option>
            <option value="NO">No</option>
            <option value="UNSPECIFIED">Unspecified</option>
          </select>
        </Field>

        <Field label="Comments">
          <textarea
            style={{ ...inputStyle, minHeight: 78, resize: "vertical" }}
            value={form.comments ?? ""}
            onChange={(e) => set("comments", e.target.value)}
          />
        </Field>

        <div
          className="col"
          style={{
            gap: 12,
            padding: 14,
            borderRadius: 10,
            border: "1px solid var(--line)",
            background: "var(--surface-2, var(--surface))",
          }}
        >
          <div style={{ fontSize: 13, fontWeight: 700 }}>Household</div>
          <Field label="Find existing family">
            <input
              style={inputStyle}
              maxLength={100}
              aria-label="Find existing family"
              value={familySearchInput}
              onChange={(e) => {
                setFamilySearchInput(e.target.value);
                if (form.family_mode === "existing") {
                  set("family_mode", "new");
                  set("family_id", "");
                  setSelectedFamily(null);
                }
              }}
              placeholder="Search suburb or member name"
            />
          </Field>
          {!familyLookupError && familySearch ? (
            <p className="faint" style={{ fontSize: 12.5, margin: 0 }}>
              {familyLookupPending
                ? "Searching families…"
                : `${families.length} famil${families.length === 1 ? "y" : "ies"} match — pick one below`}
            </p>
          ) : null}
          {familyLookupError ? (
            <div className="row" style={{ gap: 10, alignItems: "center" }}>
              <p className="faint" style={{ fontSize: 12.5, margin: 0 }}>
                Existing family lookup unavailable. You can continue with a new
                family or retry before selecting an existing family.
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
            <p className="faint" style={{ fontSize: 12.5, margin: 0 }}>
              Showing first {FAMILY_OPTION_LIMIT} families. Refine search for
              more.
            </p>
          ) : null}
          <Field label="Family" required>
            <select
              style={inputStyle}
              aria-label="Family selection"
              disabled={familySelectDisabled}
              value={familyMode === "new" ? "__new__" : familyId}
              onChange={(e) => {
                if (e.target.value === "__new__") {
                  set("family_mode", "new");
                  set("family_id", "");
                  setSelectedFamily(null);
                } else {
                  set("family_mode", "existing");
                  set("family_id", e.target.value);
                  setSelectedFamily(
                    families.find((family) => family.id === e.target.value) ??
                      null,
                  );
                  setFamilySearchInput("");
                  setFamilySearch("");
                }
              }}
            >
              <option value="__new__">Create new one-person family…</option>
              <option value="" disabled={familyMode === "existing"}>
                Select an existing family…
              </option>
              {familyOptions.map((f) => (
                <option key={f.id} value={f.id}>
                  {familyOptionLabel(f)}
                </option>
              ))}
            </select>
          </Field>
          {familyMode === "new" ? (
            <Field label="Suburb" required>
              <SuburbInput
                value={form.new_suburb}
                onChange={(v) => set("new_suburb", v)}
                state={centre?.state}
                required
                placeholder="Select a suburb"
              />
            </Field>
          ) : (
            <p className="faint" style={{ fontSize: 12.5, margin: 0 }}>
              Suburb comes from the selected family.
            </p>
          )}
          <div className="phone-tree-pending" style={{ cursor: "default" }}>
            <span className="row" style={{ gap: 8 }}>
              <Icon name="file" style={{ width: 16, height: 16 }} />
              <strong>Phone-tree form</strong>
            </span>
            <span className="faint">
              {pendingPhoneTree
                ? `${pendingPhoneTree.name} · uploaded when you save`
                : "Optional. Uploaded when you save this person."}
            </span>
            <div className="row phone-tree-actions" style={{ gap: 8 }}>
              <input
                ref={phoneTreeInputRef}
                type="file"
                accept={PHONE_TREE_ACCEPT}
                hidden
                aria-label="Upload household phone-tree form"
                onChange={(event) => {
                  const file = event.target.files?.[0] ?? null;
                  setPendingPhoneTree(file);
                  event.target.value = "";
                }}
              />
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => phoneTreeInputRef.current?.click()}
              >
                <Icon name="upload" style={{ width: 14, height: 14 }} />
                {pendingPhoneTree ? "Replace form" : "Choose form"}
              </button>
              {pendingPhoneTree ? (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={clearPendingPhoneTree}
                >
                  Remove
                </button>
              ) : null}
            </div>
          </div>
        </div>

        <label className="row" style={{ gap: 8, alignItems: "center" }}>
          <input
            type="checkbox"
            checked={form.waitlist.on_waitlist}
            onChange={(e) => setWaitlist({ on_waitlist: e.target.checked })}
          />
          <span style={{ fontSize: 13.5 }}>Add to seva waitlist</span>
        </label>
        {form.waitlist.on_waitlist && (
          <div className="task8-pipeline-details">
            <strong>Pipeline details</strong>
            <Field label="Birth year" required>
              <input
                style={inputStyle}
                type="number"
                value={form.waitlist.birth_year ?? ""}
                onChange={(e) =>
                  setWaitlist({
                    birth_year: e.target.value ? Number(e.target.value) : null,
                  })
                }
              />
            </Field>
            <Field label="Current occupation" required>
              <input
                style={inputStyle}
                value={form.waitlist.current_occupation ?? ""}
                onChange={(e) =>
                  setWaitlist({ current_occupation: e.target.value })
                }
              />
            </Field>
          </div>
        )}
      </div>
      <DuplicateReviewDialog
        showEmail={false}

        open={duplicateCandidate !== null}
        candidate={duplicateCandidate}
        candidates={duplicateCandidates}
        submitted={{
          first_name: form.first_name,
          last_name: form.last_name,
          mobile: form.mobile,
          suburb:
            familyMode === "new"
              ? form.new_suburb
              : selectedFamilyForCentre?.suburb,
        }}
        centreId={centreId || ""}
        onOpenChange={(open) => {
          if (!open) setDuplicateCandidate(null);
        }}
        onConfirm={confirmDuplicateReview}
        submitting={create.isPending}
        conflictMessage={duplicateConflict}
      />
    </div>
  );
}
