"use client";

/**
 * Add sangat person — FULL PAGE form. Mirrors Add sevadar page. Creates a new
 * sangat person scoped to current centre, then opens new profile.
 */
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { SuburbInput } from "@/components/suburb-input";
import { useCreateSangat, type SangatCreate } from "@/lib/sangat-api";
import type { ContactPreference, Gender, Title } from "@/lib/api-types";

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
        {required && <span style={{ color: "var(--discont)" }}> *</span>}
      </span>
      {children}
    </label>
  );
}

export default function AddSangatPage() {
  const router = useRouter();
  const { centre, centreId } = useCentre();
  const create = useCreateSangat();

  const [form, setForm] = React.useState<SangatCreate>({
    centre_id: "",
    first_name: "",
    last_name: "",
    gender: "U",
    mobile: "",
    alt_phone: "",
    email: "",
    suburb: "",
    on_waitlist: false,
  });

  const set = <K extends keyof SangatCreate>(k: K, v: SangatCreate[K]) =>
    setForm((f) => ({ ...f, [k]: v }));

  const canSave = !!centreId && !!(form.first_name ?? "").trim();

  const onSave = () => {
    if (!centreId) return toast.error("Select a centre first");
    if (!(form.first_name ?? "").trim())
      return toast.error("First name is required");
    create.mutate(
      { ...form, centre_id: centreId },
      {
        onSuccess: (data) => {
          toast.success("Sangat person created");
          router.push(`/sangat/${data.id}`);
        },
        onError: () => toast.error("Could not create sangat person"),
      },
    );
  };

  return (
    <div className="page fade-in">
      <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
        <Link className="btn btn-ghost btn-sm" href="/sangat">
          <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> Sangat
        </Link>
      </div>

      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} Centre</div>
          <h1 className="title">Add sangat person</h1>
          <p className="subtitle">
            Creates a new sangat person for this centre.
          </p>
        </div>
      </div>

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 16 }}>
          Personal details
        </h2>
        <div
          style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}
        >
          <Field label="Title">
            <select
              style={inputStyle}
              value={form.title ?? ""}
              onChange={(e) =>
                set("title", e.target.value ? (e.target.value as Title) : null)
              }
            >
              <option value="">—</option>
              <option value="Mr">Mr</option>
              <option value="Mrs">Mrs</option>
              <option value="Ms">Ms</option>
              <option value="Dr">Dr</option>
              <option value="Other">Other</option>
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
          <Field label="Last name">
            <input
              style={inputStyle}
              value={form.last_name ?? ""}
              onChange={(e) => set("last_name", e.target.value)}
            />
          </Field>
          <Field label="Gender">
            <select
              style={inputStyle}
              value={form.gender ?? "U"}
              onChange={(e) => set("gender", e.target.value as Gender)}
            >
              <option value="M">Male</option>
              <option value="F">Female</option>
              <option value="O">Other</option>
              <option value="U">Unspecified</option>
            </select>
          </Field>
          <Field label="Suburb">
            <SuburbInput
              value={form.suburb ?? ""}
              onChange={(v) => set("suburb", v)}
              state={centre?.state}
              style={inputStyle}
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
          <Field label="Email">
            <input
              style={inputStyle}
              value={form.email ?? ""}
              onChange={(e) => set("email", e.target.value)}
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

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
          Seva waitlist
        </h2>
        <p className="faint" style={{ fontSize: 12.5, marginBottom: 14 }}>
          Place this sangat person on the Satsang seva waitlist. Capture their
          year of birth and current occupation so callers can prioritise during
          rotation.
        </p>
        <label
          className="row"
          style={{ gap: 10, alignItems: "center", cursor: "pointer" }}
        >
          <input
            type="checkbox"
            checked={!!form.on_waitlist}
            onChange={(e) => set("on_waitlist", e.target.checked)}
            style={{ width: 16, height: 16, accentColor: "var(--indigo-600)" }}
          />
          <span style={{ fontSize: 14, color: "var(--ink)", fontWeight: 600 }}>
            On the seva waitlist
          </span>
        </label>
        {form.on_waitlist && (
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "1fr 1fr",
              gap: 16,
              marginTop: 16,
            }}
          >
            <Field label="Year of birth">
              <input
                type="number"
                style={inputStyle}
                value={form.birth_year ?? ""}
                onChange={(e) =>
                  set(
                    "birth_year",
                    e.target.value ? Number(e.target.value) : null,
                  )
                }
                placeholder="e.g. 1985"
              />
            </Field>
            <Field label="Current occupation">
              <input
                style={inputStyle}
                value={form.current_occupation ?? ""}
                onChange={(e) => set("current_occupation", e.target.value)}
                placeholder="e.g. Engineer"
              />
            </Field>
          </div>
        )}
      </div>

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
        <Link className="btn btn-ghost" href="/sangat">
          Cancel
        </Link>
        <button
          className="btn btn-primary"
          disabled={!canSave || create.isPending}
          onClick={onSave}
        >
          <Icon name="plus" />{" "}
          {create.isPending ? "Creating…" : "Create sangat person"}
        </button>
      </div>
    </div>
  );
}
