"use client";

/**
 * Sangat profile — FULL PAGE. Works for every sangat person (sevadar or not).
 * For sevadars it links through to the richer sevadar profile.
 */
import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { Avatar, Badge, GenderTag, fullName } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { fileUrl } from "@/lib/api";
import { useSangat, useFamilies, useAssignFamily } from "@/lib/sangat-api";
import { useUploadSangatPhoto } from "@/lib/people-api";
import {
  familyOptionLabel,
  householdDisplayLabel,
  surnameFromMembers,
} from "@/lib/family-utils";
import {
  HeadshotEditor,
  type HeadshotSelection,
} from "@/components/sevadars/headshot-editor";

const STATUS_LABEL: Record<string, string> = {
  ACTIVE: "Active",
  INACTIVE: "Inactive",
  DECEASED: "Deceased",
  MOVED: "Moved",
};

function fmtPhone(p?: string | null) {
  if (!p) return "—";
  const d = p.replace(/\s/g, "");
  if (/^04\d{8}$/.test(d))
    return d.slice(0, 4) + " " + d.slice(4, 7) + " " + d.slice(7);
  return p;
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

export default function SangatProfilePage() {
  const params = useParams<{ sangatId: string }>();
  const router = useRouter();
  const { data: m, isLoading, isError } = useSangat(params.sangatId);
  const { centreId } = useCentre();
  const { data: families } = useFamilies({ centreId });
  const assignFamily = useAssignFamily(params.sangatId);
  const [showFam, setShowFam] = React.useState(false);
  const [famChoice, setFamChoice] = React.useState("");
  const [newSuburb, setNewSuburb] = React.useState("");
  const uploadPhoto = useUploadSangatPhoto(params.sangatId);
  const onPhotoUpload = (selection: HeadshotSelection) => {
    uploadPhoto.mutate(selection, {
      onSuccess: () => toast.success("Photo updated"),
      onError: () => toast.error("Could not upload photo"),
    });
  };

  if (!m) {
    return (
      <div className="page page-wide fade-in">
        <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
          <Link className="btn btn-ghost btn-sm" href="/sangat">
            <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> Sangat
          </Link>
        </div>
        <div className="empty card card-pad" style={{ padding: "60px 30px" }}>
          <span className="faint">
            {isError
              ? "Sangat person not found."
              : isLoading
                ? "Loading sangat person…"
                : "Sangat person not found."}
          </span>
        </div>
      </div>
    );
  }

  const name = fullName(m.first_name, m.last_name, m.middle_name);
  const householdLabel = householdDisplayLabel({
    surname: surnameFromMembers([{ last_name: m.last_name }, ...m.household]),
    humanRef: m.family_label,
  });

  return (
    <div className="page page-wide fade-in">
      {/* breadcrumb */}
      <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
        <Link className="btn btn-ghost btn-sm" href="/sangat">
          <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> Sangat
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
            background: "oklch(0.32 0.035 262)",
            color: "white",
            padding: "24px 28px",
          }}
        >
          <div className="row" style={{ gap: 18, alignItems: "flex-start" }}>
            <HeadshotEditor
              name={name}
              onUpload={onPhotoUpload}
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
              <Avatar
                name={name}
                size={76}
                square
                src={fileUrl(m.photo_url)}
                tone="gold"
              />
              <span
                aria-hidden
                style={{
                  position: "absolute",
                  right: -4,
                  bottom: -4,
                  width: 24,
                  height: 24,
                  borderRadius: "50%",
                  background: "var(--surface)",
                  color: "var(--indigo)",
                  display: "grid",
                  placeItems: "center",
                  boxShadow: "var(--shadow-sm)",
                  border: "1px solid var(--line)",
                }}
              >
                <Icon name="upload" style={{ width: 12, height: 12 }} />
              </span>
            </HeadshotEditor>
            <div className="grow" style={{ flex: 1 }}>
              <div className="row" style={{ gap: 10 }}>
                <h1
                  style={{
                    fontSize: 24,
                    fontWeight: 800,
                    margin: 0,
                    letterSpacing: "-0.4px",
                  }}
                >
                  {name}
                </h1>
                <GenderTag g={m.gender} />
              </div>
              <div
                className="row"
                style={{
                  gap: 14,
                  marginTop: 8,
                  fontSize: 13,
                  color: "oklch(0.82 0.02 262)",
                  flexWrap: "wrap",
                }}
              >
                {householdLabel && <span>{householdLabel}</span>}
                {m.age != null && (
                  <>
                    <span>·</span>
                    <span>{m.age} yrs</span>
                  </>
                )}
                {m.suburb && (
                  <>
                    <span>·</span>
                    <span>{m.suburb}</span>
                  </>
                )}
              </div>
              <div className="row" style={{ gap: 8, marginTop: 14 }}>
                {m.is_sevadar ? (
                  <Badge kind="gray" dot="var(--indigo)">
                    Sevadar{m.seva_area ? ` · ${m.seva_area}` : ""}
                  </Badge>
                ) : (
                  <Badge kind="gray" dot="var(--ink-faint)">
                    Community sangat
                  </Badge>
                )}
                <Badge kind="gray">{STATUS_LABEL[m.status] ?? m.status}</Badge>
              </div>
            </div>
            <div className="row" style={{ gap: 8 }}>
              <Link
                className="btn btn-sm"
                href={`/sangat/${m.id}/edit`}
                style={{ color: "white", background: "oklch(0.42 0.05 262)" }}
              >
                <Icon name="edit" style={{ width: 15, height: 15 }} /> Edit
              </Link>
              {!m.is_sevadar && (
                <Link
                  className="btn btn-sm"
                  href={`/sevadars/new?sangat_id=${m.id}`}
                  style={{ color: "white", background: "oklch(0.42 0.05 262)" }}
                >
                  <Icon name="people" style={{ width: 15, height: 15 }} />{" "}
                  Create sevadar
                </Link>
              )}
              {m.is_sevadar && m.sevadar_id && (
                <Link
                  className="btn btn-sm"
                  href={`/sevadars/${m.sevadar_id}`}
                  style={{ color: "white", background: "oklch(0.42 0.05 262)" }}
                >
                  <Icon name="people" style={{ width: 15, height: 15 }} />{" "}
                  Sevadar profile
                </Link>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* body */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 28 }}>
        <div>
          <h2 className="sec" style={{ fontSize: 14, marginBottom: 11 }}>
            Contact details
          </h2>
          <Row label="Title" value={m.title || "—"} />
          <Row label="Full name" value={name} icon="user" />
          <Row label="Gender" value={m.gender ?? "—"} />
          <Row label="Mobile" value={fmtPhone(m.mobile)} icon="phone" />
          <Row label="Alt. phone" value={fmtPhone(m.alt_phone)} icon="phone" />
          <Row label="Email" value={m.email || "—"} icon="mail" />
          <Row label="Suburb" value={m.suburb ?? "—"} icon="mapPin" />
          <Row
            label="Contact pref."
            value={
              m.contact_preference === "YES"
                ? "Yes"
                : m.contact_preference === "NO"
                  ? "No"
                  : "—"
            }
          />
          {m.comments && <Row label="Comments" value={m.comments} />}
        </div>

        <div>
          <div
            className="row"
            style={{
              justifyContent: "space-between",
              alignItems: "center",
              marginBottom: 11,
            }}
          >
            <h2 className="sec" style={{ fontSize: 14, margin: 0 }}>
              Household{householdLabel ? ` · ${householdLabel}` : ""}
            </h2>
            <button
              className="btn btn-ghost btn-sm"
              onClick={() => setShowFam((v) => !v)}
            >
              <Icon name="edit" style={{ width: 13, height: 13 }} />{" "}
              {m.family_id ? "Change family" : "Assign family"}
            </button>
          </div>
          {showFam && (
            <div className="card card-pad" style={{ marginBottom: 12 }}>
              <div className="col" style={{ gap: 10 }}>
                <div
                  className="row"
                  style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}
                >
                  <select
                    style={{
                      border: "1px solid var(--line-strong)",
                      borderRadius: 8,
                      padding: "7px 10px",
                      fontSize: 13,
                      background: "var(--surface)",
                      color: "var(--ink)",
                      flex: 1,
                      minWidth: 200,
                    }}
                    value={famChoice}
                    onChange={(e) => setFamChoice(e.target.value)}
                  >
                    <option value="">Select a family…</option>
                    {families?.map((f) => (
                      <option key={f.id} value={f.id}>
                        {familyOptionLabel(f)}
                      </option>
                    ))}
                  </select>
                  <button
                    className="btn btn-sm"
                    disabled={!famChoice || assignFamily.isPending}
                    onClick={() =>
                      assignFamily.mutate(
                        { family_id: famChoice },
                        {
                          onSuccess: () => {
                            toast.success("Family assigned");
                            setFamChoice("");
                            setShowFam(false);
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
                  style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}
                >
                  <input
                    style={{
                      border: "1px solid var(--line-strong)",
                      borderRadius: 8,
                      padding: "7px 10px",
                      fontSize: 13,
                      background: "var(--surface)",
                      color: "var(--ink)",
                      flex: 1,
                      minWidth: 160,
                    }}
                    placeholder="Suburb for new family"
                    value={newSuburb}
                    onChange={(e) => setNewSuburb(e.target.value)}
                  />
                  <button
                    className="btn btn-ghost btn-sm"
                    disabled={assignFamily.isPending || !newSuburb.trim()}
                    onClick={() =>
                      assignFamily.mutate(
                        { suburb: newSuburb.trim() },
                        {
                          onSuccess: () => {
                            toast.success("New family created");
                            setNewSuburb("");
                            setShowFam(false);
                          },
                          onError: () => toast.error("Could not create family"),
                        },
                      )
                    }
                  >
                    <Icon name="plus" style={{ width: 13, height: 13 }} /> New
                  </button>
                </div>
              </div>
            </div>
          )}
          {m.household.length === 0 ? (
            <div className="card card-pad">
              <p className="faint" style={{ fontSize: 13, margin: 0 }}>
                Not linked to a household, or the only recorded sangat person.
              </p>
            </div>
          ) : (
            <div className="card" style={{ overflow: "hidden" }}>
              {m.household.map((h, i) => {
                const hname = fullName(h.first_name, h.last_name);
                return (
                  <div
                    key={h.id}
                    className="row"
                    style={{
                      gap: 11,
                      padding: "11px 15px",
                      borderTop:
                        i === 0 ? "none" : "1px solid var(--line-soft)",
                      cursor: "pointer",
                    }}
                    onClick={() => router.push(`/sangat/${h.id}`)}
                  >
                    <Avatar name={hname} size={30} />
                    <span
                      className="grow"
                      style={{
                        flex: 1,
                        fontWeight: 600,
                        fontSize: 13.5,
                        color: "var(--ink)",
                      }}
                    >
                      {hname}
                    </span>
                    {h.is_sevadar && <Badge kind="indigo">Sevadar</Badge>}
                    <Icon
                      name="chevRight"
                      style={{
                        width: 15,
                        height: 15,
                        color: "var(--ink-faint)",
                      }}
                    />
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
