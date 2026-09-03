"use client";

/**
 * Edit sangat person — FULL PAGE form (per design rule: edit forms are pages,
 * not drawers). Mirrors the sevadar edit page. Loads current values, PATCHes
 * changed fields, returns to sangat profile on save.
 */
import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { PhoneTreeUpload } from "@/components/families/phone-tree-upload";
import { useCentre } from "@/components/centre-context";
import { fullName } from "@/components/primitives";
import { SuburbInput } from "@/components/suburb-input";
import { displayReference } from "@/lib/id-display";
import { formatApiError } from "@/lib/api-error";
import {
  useSangat,
  useUpdateSangat,
  useFamilies,
  useAssignFamily,
  SANGAT_STATUS_OPTIONS,
  type SangatUpdate,
} from "@/lib/sangat-api";
import type {
  ContactPreference,
  Gender,
  SangatDetail,
  SangatStatus,
  Title,
} from "@/lib/api-types";
import {
  familyOptionLabel,
  householdDisplayLabel,
  surnameFromMembers,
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
      email: undefined,
      birth_year: undefined,
      current_occupation: undefined,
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
  const update = useUpdateSangat(sangatId);
  const [submitError, setSubmitError] = React.useState<string | null>(null);
  const { centre, centreId } = useCentre();
  const { data: families } = useFamilies({ centreId });
  const assignFamily = useAssignFamily(sangatId);
  const [famChoice, setFamChoice] = React.useState("");
  const [newSuburb, setNewSuburb] = React.useState("");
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
    surname: surnameFromMembers([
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
  const onSave = () => {
    setSubmitError(null);
    if (!form.first_name?.trim()) return toast.error("First name is required");
    if (!form.last_name?.trim()) return toast.error("Family name is required");
    if (!form.gender) return toast.error("Gender is required");
    if (!form.status) return toast.error("Status is required");
    const waitlist = form.waitlist;
    const requiresPipelineFields =
      waitlist?.on_waitlist &&
      !sangat.sevadar?.has_active_seva &&
      !sangat.sevadar;
    if (requiresPipelineFields && !waitlist?.email?.trim())
      return toast.error("Email is required for the seva waitlist");
    if (requiresPipelineFields && waitlist?.birth_year == null)
      return toast.error("Birth year is required for the seva waitlist");
    if (requiresPipelineFields && !waitlist?.current_occupation?.trim())
      return toast.error(
        "Current occupation is required for the seva waitlist",
      );
    // Only report a waitlist move when the flag actually changed; an ordinary
    // edit must not claim the person was removed from a list they were not on.
    const wasOnWaitlist = sangat.on_waitlist;
    const nowOnWaitlist = !!waitlist?.on_waitlist;
    update.mutate(form, {
      onSuccess: (data) => {
        if (wasOnWaitlist && !nowOnWaitlist) {
          toast.success("Removed from seva waitlist");
        } else if (!wasOnWaitlist && nowOnWaitlist) {
          toast.success(
            data?.sevadar?.status === "Pipeline"
              ? "Added to seva waitlist as Pipeline"
              : "Added to seva waitlist",
          );
        } else {
          toast.success("Sangat person updated");
        }
        router.push(`/sangat/${sangatId}`);
      },
      onError: (error) => {
        const message = formatApiError(
          error,
          "Could not save changes. Check the fields and try again.",
        );
        setSubmitError(message);
        toast.error(message);
      },
    });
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

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 16 }}>
          Personal details
        </h2>
        <div className="task8-form-grid">
          <Field label="Title">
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
              onChange={(e) =>
                set("gender", (e.target.value || null) as Gender | null)
              }
            >
              <option value="">—</option>
              <option value="MALE">Male</option>
              <option value="FEMALE">Female</option>
            </select>
          </Field>
          <Field label="Household suburb">
            <input
              style={{ ...inputStyle, opacity: 0.85 }}
              value={sangat.suburb ?? ""}
              readOnly
              placeholder="Set via family assign"
            />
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
            <Field label="Email" required>
              <input
                style={inputStyle}
                type="email"
                value={form.waitlist.email ?? ""}
                onChange={(e) => setWaitlist({ email: e.target.value })}
              />
            </Field>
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

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
          Family
        </h2>
        <p className="faint" style={{ fontSize: 12.5, marginBottom: 14 }}>
          Every sangat person belongs to a household. Join an existing family or
          create a new one with a suburb.
        </p>
        <div className="faint" style={{ fontSize: 12.5, marginBottom: 12 }}>
          Current family:{" "}
          {sangat.family_id ? (
            <span
              style={{ fontSize: 12.5, color: "var(--ink)", fontWeight: 600 }}
            >
              {householdLabel ?? "—"}
              {sangat.suburb ? ` · ${sangat.suburb}` : ""}
            </span>
          ) : (
            <span>None (assign required)</span>
          )}
        </div>
        <div
          className="row"
          style={{ gap: 10, alignItems: "center", flexWrap: "wrap" }}
        >
          <select
            style={{ ...inputStyle, width: "auto", minWidth: 280, flex: 1 }}
            value={famChoice}
            onChange={(e) => setFamChoice(e.target.value)}
          >
            <option value="">Select an existing family…</option>
            {families?.map((f) => (
              <option key={f.id} value={f.id}>
                {familyOptionLabel(f)}
              </option>
            ))}
          </select>
          <button
            className="btn"
            disabled={!famChoice || assignFamily.isPending}
            onClick={() =>
              assignFamily.mutate(
                { family_id: famChoice },
                {
                  onSuccess: () => {
                    toast.success("Family assigned");
                    setFamChoice("");
                  },
                  onError: () => toast.error("Could not assign family"),
                },
              )
            }
          >
            Assign
          </button>
        </div>
        <div
          className="row"
          style={{
            gap: 10,
            alignItems: "center",
            flexWrap: "wrap",
            marginTop: 12,
          }}
        >
          <div style={{ flex: 1, minWidth: 200 }}>
            <SuburbInput
              value={newSuburb}
              onChange={setNewSuburb}
              state={centre?.state}
              style={inputStyle}
              placeholder="Suburb for new family"
            />
          </div>
          <button
            className="btn btn-ghost"
            disabled={assignFamily.isPending || !newSuburb.trim()}
            onClick={() =>
              assignFamily.mutate(
                { suburb: newSuburb.trim() },
                {
                  onSuccess: () => {
                    toast.success("New family created");
                    setNewSuburb("");
                  },
                  onError: () => toast.error("Could not create family"),
                },
              )
            }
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
          Keep current household phone-tree form with this family record.
        </p>
        <PhoneTreeUpload
          familyId={sangat.family_id ?? null}
          sangatId={sangatId}
          centreId={sangat.centre_id}
          current={sangat.phone_tree}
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
          disabled={update.isPending}
          onClick={onSave}
        >
          <Icon name="check" /> {update.isPending ? "Saving…" : "Save changes"}
        </button>
      </div>
    </div>
  );
}
