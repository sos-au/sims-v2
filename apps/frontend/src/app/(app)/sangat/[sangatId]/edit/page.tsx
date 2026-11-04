"use client";

/**
 * Edit sangat person — FULL PAGE form (per design rule: edit forms are pages,
 * not drawers). Mirrors the sevadar edit page. Loads current values, PATCHes
 * changed fields, returns to sangat profile on save.
 */
import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { PhoneTreeUpload } from "@/components/families/phone-tree-upload";
import { FamilySearchCombobox } from "@/components/families/family-search-combobox";
import { useCentre } from "@/components/centre-context";
import { fullName } from "@/components/primitives";
import { SuburbInput } from "@/components/suburb-input";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { BirthYearSelect } from "@/components/birth-year-select";
import { displayReference } from "@/lib/id-display";
import type { UserFeedbackError } from "@/lib/api-error";
import { useQueryClient } from "@tanstack/react-query";
import {
  useSangat,
  useUpdateSangat,
  useAssignFamily,
  uploadFamilyPhoneTree,
  deleteFamilyPhoneTree,
  SANGAT_STATUS_OPTIONS,
  type SangatUpdate,
} from "@/lib/sangat-api";
import { queryKeys } from "@/lib/query-keys";
import type {
  ContactPreference,
  FamilyItem,
  Gender,
  SangatDetail,
  SangatStatus,
  Title,
} from "@/lib/api-types";
import {
  familyItemFromSangat,
  familyOptionLabel,
  householdDisplayLabel,
  surnamesFromMembers,
} from "@/lib/family-utils";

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

const familyChoiceLabelStyle: React.CSSProperties = {
  gridColumn: "1 / -1",
  fontSize: 12.5,
  fontWeight: 700,
  color: "var(--ink-soft)",
};

const readOnlyInputStyle: React.CSSProperties = {
  ...inputStyle,
  background: "var(--paper-2)",
  color: "var(--ink-faint)",
  border: "1px solid var(--line)",
  cursor: "default",
  opacity: 0.9,
};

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

export default function EditSangatPage() {
  const params = useParams<{ sangatId: string }>();
  const { data: sangat, isLoading } = useSangat(params.sangatId);

  if (isLoading || !sangat) {
    return (
      <div className="page fade-in field-sheet field-sheet-form">
        <div className="empty card card-pad" style={{ padding: "60px 30px" }}>
          <span className="faint">Loading…</span>
        </div>
      </div>
    );
  }

  return (
    <EditSangatForm
      key={sangat.id}
      sangat={sangat}
      sangatId={params.sangatId}
    />
  );
}

type PendingFamilyChange =
  | {
      kind: "existing";
      family_id: string;
      label: string;
      suburb: string | null;
      postcode: string | null;
    }
  | { kind: "new"; suburb: string };

function sangatToForm(sangat: SangatDetail): SangatUpdate {
  return {
    first_name: sangat.first_name ?? "",
    last_name: sangat.last_name ?? "",
    title: sangat.title ? (sangat.title as Title) : null,
    middle_name: sangat.middle_name ?? "",
    gender: (sangat.gender as Gender) ?? null,
    mobile: sangat.mobile ?? "",
    alt_phone: sangat.alt_phone ?? "",
    status: sangat.status,
    contact_preference: (sangat.contact_preference ??
      "UNSPECIFIED") as ContactPreference,
    comments: sangat.comments ?? "",
    waitlist: {
      on_waitlist: sangat.on_waitlist,
      birth_year: sangat.sevadar?.birth_year ?? undefined,
      current_occupation: sangat.sevadar?.current_occupation ?? undefined,
    },
  };
}

function EditSangatForm({
  sangat,
  sangatId,
}: {
  sangat: SangatDetail;
  sangatId: string;
}) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const update = useUpdateSangat(sangatId);
  const [submitError, setSubmitError] =
    React.useState<UserFeedbackError | null>(null);
  const { centre, centreId, centres = [] } = useCentre();
  // The person's centre is shown as it stands and only becomes editable when
  // the operator asks. form.centre_id stays unset until then, so an ordinary
  // edit never moves anybody.
  const [changeCentre, setChangeCentre] = React.useState(false);
  const assignFamily = useAssignFamily(sangatId);
  const [pendingPhoneTree, setPendingPhoneTree] = React.useState<File | null>(
    null,
  );
  const [pendingPhoneTreeRemoval, setPendingPhoneTreeRemoval] =
    React.useState(false);
  const [isSavingPhoneTree, setIsSavingPhoneTree] = React.useState(false);
  const [famChoice, setFamChoice] = React.useState("");
  const [selectedFamily, setSelectedFamily] = React.useState<FamilyItem | null>(
    null,
  );
  const [newSuburb, setNewSuburb] = React.useState("");
  const [pendingFamily, setPendingFamily] =
    React.useState<PendingFamilyChange | null>(null);
  const [form, setForm] = React.useState<SangatUpdate>(() =>
    sangatToForm(sangat),
  );
  const set = <K extends keyof SangatUpdate>(k: K, v: SangatUpdate[K]) =>
    setForm((f) => ({ ...f, [k]: v }));
  const setWaitlist = (patch: Partial<NonNullable<SangatUpdate["waitlist"]>>) =>
    setForm((f) => ({
      ...f,
      waitlist: { ...f.waitlist, ...patch } as SangatUpdate["waitlist"],
    }));

  const householdLabel = householdDisplayLabel({
    surname: surnamesFromMembers([
      { last_name: form.last_name ?? sangat.last_name },
      ...sangat.household,
    ]),
    humanRef: sangat.family_label,
  });
  const firstName = form.first_name?.trim() || null;
  const lastName = form.last_name?.trim() || null;
  const middleName = form.middle_name?.trim() || null;
  const displayName = [firstName, middleName, lastName].some(Boolean)
    ? fullName(firstName, lastName, middleName)
    : "Sangat";

  const pendingFamilyLabel = React.useMemo(() => {
    if (!pendingFamily) return null;
    if (pendingFamily.kind === "new") {
      return `New family · ${pendingFamily.suburb}`;
    }
    return pendingFamily.label;
  }, [pendingFamily]);

  // Household suburb/postcode are family-owned (Decision 031), not Sangat fields.
  const householdSuburb = pendingFamily
    ? pendingFamily.suburb
    : (sangat.suburb ?? "");
  const householdPostcode =
    pendingFamily?.kind === "existing"
      ? (pendingFamily.postcode ?? "")
      : pendingFamily?.kind === "new"
        ? ""
        : (sangat.postcode ?? "");

  const pinnedFamilies = React.useMemo(() => {
    const current = familyItemFromSangat(sangat);
    return current ? [current] : [];
  }, [sangat]);

  const householdMembers = React.useMemo(() => {
    const family = familyItemFromSangat(sangat);
    return family?.sangats ?? [];
  }, [sangat]);

  const familyChangeNeeded =
    pendingFamily !== null &&
    (pendingFamily.kind === "new" ||
      pendingFamily.family_id !== (sangat.family_id ?? null));

  const onSave = async () => {
    setSubmitError(null);
    if (!form.title) return feedback.error("Title is required");
    if (!form.first_name?.trim())
      return feedback.error("First name is required");
    if (!form.last_name?.trim())
      return feedback.error("Family name is required");
    if (!form.gender) return feedback.error("Gender is required");
    if (!form.status) return feedback.error("Status is required");
    const waitlist = form.waitlist;
    const requiresPipelineFields =
      waitlist?.on_waitlist &&
      !sangat.sevadar?.has_active_seva &&
      !sangat.sevadar;
    if (requiresPipelineFields && waitlist?.birth_year == null)
      return feedback.error("Birth year is required for the seva waitlist");
    if (requiresPipelineFields && !waitlist?.current_occupation?.trim())
      return feedback.error(
        "Current occupation is required for the seva waitlist",
      );

    const wasOnWaitlist = sangat.on_waitlist;
    const nowOnWaitlist = !!waitlist?.on_waitlist;
    const phoneTreeChangePending =
      pendingPhoneTree !== null || pendingPhoneTreeRemoval;
    if (phoneTreeChangePending && !sangat.family_id && !familyChangeNeeded) {
      return feedback.error(
        "Assign a family before changing the phone-tree form",
      );
    }
    try {
      const data = await update.mutateAsync({
        ...form,
        suburb: undefined,
      });
      let familyIdForPhoneTree = sangat.family_id ?? null;
      if (phoneTreeChangePending || familyChangeNeeded)
        setIsSavingPhoneTree(true);
      try {
        if (pendingPhoneTreeRemoval && sangat.family_id) {
          await deleteFamilyPhoneTree(sangat.family_id);
        }
        if (familyChangeNeeded && pendingFamily) {
          const assigned =
            pendingFamily.kind === "existing"
              ? await assignFamily.mutateAsync({
                  family_id: pendingFamily.family_id,
                })
              : await assignFamily.mutateAsync({
                  suburb: pendingFamily.suburb,
                  ...(centre?.state ? { state: centre.state } : {}),
                });
          familyIdForPhoneTree = assigned.family_id ?? familyIdForPhoneTree;
        }
        if (pendingPhoneTree) {
          if (!familyIdForPhoneTree) {
            throw new Error("No family available for phone-tree upload");
          }
          await uploadFamilyPhoneTree(familyIdForPhoneTree, pendingPhoneTree);
        }
        if (phoneTreeChangePending) {
          queryClient.invalidateQueries({ queryKey: queryKeys.familiesAll });
          queryClient.invalidateQueries({ queryKey: queryKeys.sangatAll });
          queryClient.invalidateQueries({ queryKey: queryKeys.sangats.all });
          queryClient.invalidateQueries({
            queryKey: queryKeys.sangat(sangatId),
          });
        }
      } catch {
        feedback.error(
          "Person updated, but family or phone-tree changes could not be saved",
        );
        router.push(`/sangat/${sangatId}`);
        return;
      } finally {
        if (phoneTreeChangePending || familyChangeNeeded)
          setIsSavingPhoneTree(false);
      }
      if (wasOnWaitlist && !nowOnWaitlist) {
        feedback.success("Removed from seva waitlist");
      } else if (!wasOnWaitlist && nowOnWaitlist) {
        feedback.success(
          data?.sevadar?.status === "Pipeline"
            ? "Added to seva waitlist as Pipeline"
            : "Added to seva waitlist",
        );
      } else {
        feedback.success("Sangat person updated");
      }
      router.push(`/sangat/${sangatId}`);
    } catch (error) {
      const normalized = feedback.errorFrom(error, {
        title: "Could not save changes",
        description: "Check the fields and try again.",
      });
      setSubmitError(normalized);
    }
  };

  return (
    <div className="page fade-in field-sheet field-sheet-form">
      <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
        <Link className="btn btn-ghost btn-sm" href={`/sangat/${sangatId}`}>
          <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> Back to
          profile
        </Link>
      </div>

      <div className="page-head">
        <div>
          <div className="eyebrow">Edit sangat person</div>
          <h1 className="title">{displayName}</h1>
          <div className="faint" style={{ fontSize: 13, marginTop: 4 }}>
            Sangat ID {displayReference(sangat.human_ref)}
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
      </div>

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 16 }}>
          Personal details
        </h2>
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
              onChange={(e) =>
                set("gender", (e.target.value || null) as Gender | null)
              }
            >
              <option value="">—</option>
              <option value="MALE">Male</option>
              <option value="FEMALE">Female</option>
            </select>
          </Field>
          <Field label="Mobile">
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
          <Field label="Household suburb">
            <input
              className="input-readonly"
              style={readOnlyInputStyle}
              value={householdSuburb || ""}
              readOnly
              tabIndex={-1}
              aria-label="Household suburb"
              placeholder={
                pendingFamily || sangat.family_id
                  ? undefined
                  : "No family assigned"
              }
            />
          </Field>
          <Field label="Postcode">
            <input
              className="input-readonly"
              style={readOnlyInputStyle}
              value={householdPostcode || ""}
              readOnly
              tabIndex={-1}
              aria-label="Postcode"
              placeholder={
                pendingFamily || sangat.family_id
                  ? undefined
                  : "No family assigned"
              }
            />
          </Field>
          <Field label="Centre">
            {changeCentre ? (
              <select
                style={inputStyle}
                value={form.centre_id ?? sangat.centre_id ?? ""}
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
                  centres.find((item) => item.id === sangat.centre_id)?.name ??
                  ""
                }
              />
            )}
          </Field>
          <label
            className="row"
            style={{ gap: 6, alignItems: "center", fontSize: 12.5 }}
          >
            <input
              type="checkbox"
              checked={changeCentre}
              onChange={(e) => {
                setChangeCentre(e.target.checked);
                set(
                  "centre_id",
                  e.target.checked ? sangat.centre_id : undefined,
                );
              }}
            />
            <span className="faint">Change centre</span>
          </label>
          {changeCentre && householdMembers.length > 1 && (
            <p
              className="faint"
              style={{ fontSize: 12.5, marginTop: 8, marginBottom: 0 }}
            >
              Changing centre takes them out of this household and gives them
              their own at the same address. The other members stay here.
              Applies when you save.
            </p>
          )}
        </div>
      </div>

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 16 }}>
          Sangat status
        </h2>
        <div className="task8-form-grid">
          <Field label="Status" required>
            <select
              style={inputStyle}
              value={form.status ?? "ACTIVE"}
              onChange={(e) => set("status", e.target.value as SangatStatus)}
            >
              {SANGAT_STATUS_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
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
          <Field label="Comments">
            <textarea
              style={{ ...inputStyle, minHeight: 78, resize: "vertical" }}
              value={form.comments ?? ""}
              onChange={(e) => set("comments", e.target.value)}
            />
          </Field>
        </div>
      </div>

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
          Seva waitlist
        </h2>
        <p className="faint" style={{ fontSize: 12.5, marginBottom: 14 }}>
          Place this sangat person on the Satsang seva waitlist.
        </p>
        <label
          className="row"
          style={{ gap: 10, alignItems: "center", cursor: "pointer" }}
        >
          <input
            type="checkbox"
            checked={!!form.waitlist?.on_waitlist}
            onChange={(e) => setWaitlist({ on_waitlist: e.target.checked })}
            style={{ width: 16, height: 16, accentColor: "var(--indigo-600)" }}
          />
          <span style={{ fontSize: 14, color: "var(--ink)", fontWeight: 600 }}>
            On the seva waitlist
          </span>
        </label>
        {form.waitlist?.on_waitlist && (
          <div className="task8-pipeline-details">
            <strong style={{ fontSize: 13 }}>Pipeline details</strong>
            <Field label="Birth year" required>
              <BirthYearSelect
                style={inputStyle}
                value={form.waitlist.birth_year}
                onChange={(birthYear) => setWaitlist({ birth_year: birthYear })}
                timeZone={centre?.timezone}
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

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
          Family
        </h2>
        <p className="faint" style={{ fontSize: 12.5, marginBottom: 14 }}>
          Every sangat person belongs to a household. Suburb and postcode come
          from the assigned family. Join another family or create a new
          one-person household below. Family membership changes apply when you
          save.
        </p>
        {householdMembers.length > 0 ? (
          <p className="faint" style={{ fontSize: 12.5, marginBottom: 12 }}>
            Household members:{" "}
            <span style={{ color: "var(--ink)", fontWeight: 600 }}>
              {householdMembers
                .map((member) =>
                  [member.first_name, member.last_name]
                    .filter(Boolean)
                    .join(" "),
                )
                .filter(Boolean)
                .join(", ")}
            </span>
          </p>
        ) : null}
        <div className="faint" style={{ fontSize: 12.5, marginBottom: 12 }}>
          {pendingFamily ? (
            <>
              Pending family:{" "}
              <span
                style={{ fontSize: 12.5, color: "var(--ink)", fontWeight: 600 }}
              >
                {pendingFamilyLabel}
              </span>
              <span style={{ marginLeft: 8 }}>
                (current:{" "}
                {sangat.family_id
                  ? `${householdLabel ?? "—"}${sangat.suburb ? ` · ${sangat.suburb}` : ""}`
                  : "none"}
                )
              </span>
            </>
          ) : (
            <>
              Current family:{" "}
              {sangat.family_id ? (
                <span
                  style={{
                    fontSize: 12.5,
                    color: "var(--ink)",
                    fontWeight: 600,
                  }}
                >
                  {householdLabel ?? "—"}
                  {sangat.suburb ? ` · ${sangat.suburb}` : ""}
                </span>
              ) : (
                <span>None (assign required)</span>
              )}
            </>
          )}
        </div>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "minmax(0, 1fr) auto",
            gap: 10,
            alignItems: "center",
          }}
        >
          <span style={familyChoiceLabelStyle}>Join another family</span>
          <FamilySearchCombobox
            centreId={centreId}
            value={famChoice}
            onChange={(familyId, family) => {
              setFamChoice(familyId);
              setSelectedFamily(family);
            }}
            pinnedFamilies={pinnedFamilies}
            style={{ width: "100%", minWidth: 0 }}
          />
          <button
            className="btn btn-primary"
            disabled={!famChoice}
            onClick={() => {
              setPendingFamily({
                kind: "existing",
                family_id: famChoice,
                label: selectedFamily
                  ? familyOptionLabel(selectedFamily)
                  : "Selected family",
                suburb: selectedFamily?.suburb ?? null,
                postcode: selectedFamily?.postcode ?? null,
              });
              setNewSuburb("");
              setFamChoice("");
              setSelectedFamily(null);
              feedback.info("Family change staged — save to apply");
            }}
          >
            Assign
          </button>
          <span style={{ ...familyChoiceLabelStyle, marginTop: 8 }}>
            Or select a suburb to assign this sangat member to a new family.
          </span>
          <SuburbInput
            value={newSuburb}
            onChange={setNewSuburb}
            required
            inline
            state={centre?.state}
            style={inputStyle}
            placeholder="Suburb for new one-person household"
          />
          <button
            className="btn btn-ghost"
            disabled={!newSuburb.trim()}
            onClick={() => {
              const suburb = newSuburb.trim();
              setPendingFamily({ kind: "new", suburb });
              setFamChoice("");
              feedback.info("New family staged — save to apply");
            }}
          >
            <Icon name="plus" /> New family
          </button>
        </div>
      </div>

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
          Phone-tree form
        </h2>
        <p className="faint" style={{ fontSize: 12.5, marginBottom: 14 }}>
          Upload or replace the household phone-tree form. Changes apply when
          you save.
        </p>
        <PhoneTreeUpload
          familyId={sangat.family_id ?? null}
          sangatId={sangatId}
          centreId={sangat.centre_id}
          current={sangat.phone_tree}
          deferSave
          pendingFile={pendingPhoneTree}
          pendingRemoval={pendingPhoneTreeRemoval}
          onPendingFileChange={setPendingPhoneTree}
          onPendingRemovalChange={setPendingPhoneTreeRemoval}
        />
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
        <Link className="btn btn-ghost" href={`/sangat/${sangatId}`}>
          Cancel
        </Link>
        <button
          className="btn btn-primary"
          disabled={
            update.isPending || assignFamily.isPending || isSavingPhoneTree
          }
          onClick={() => void onSave()}
        >
          <Icon name="check" />{" "}
          {update.isPending || assignFamily.isPending || isSavingPhoneTree
            ? "Saving…"
            : "Save changes"}
        </button>
      </div>
    </div>
  );
}
