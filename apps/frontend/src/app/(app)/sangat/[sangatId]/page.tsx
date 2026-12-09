"use client";

/**
 * Sangat profile — FULL PAGE. Works for every sangat person (sevadar or not).
 * For sevadars it links through to the richer sevadar profile.
 */
import {
  ActionButton as SimsActionButton,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { Avatar, Badge, GenderTag, fullName } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { fileUrl } from "@/lib/api";
import { auditLogHref } from "@/lib/audit-display";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { displayReference } from "@/lib/id-display";
import { useSangat, useAssignFamily } from "@/lib/sangat-api";
import { SANGAT_STATUS_LABELS } from "@/lib/sangat-api";
import {
  familyItemFromSangat,
  householdDisplayLabel,
  surnamesFromMembers,
} from "@/lib/family-utils";
import { PhoneTreeUpload } from "@/components/families/phone-tree-upload";
import PersonDeleteDialog from "@/components/person-delete-dialog";
import { FamilySearchCombobox } from "@/components/families/family-search-combobox";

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
      className="row sangat-profile-row"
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
  const { canInCentre } = useCurrentUser();
  const assignFamily = useAssignFamily(params.sangatId);
  const [showFam, setShowFam] = React.useState(false);
  const [famChoice, setFamChoice] = React.useState("");
  const [showDelete, setShowDelete] = React.useState(false);
  const canDelete = canInCentre("person.delete", m?.centre_id);
  const [newSuburb, setNewSuburb] = React.useState("");
  const pinnedFamilies = React.useMemo(() => {
    const current = familyItemFromSangat(m ?? { id: "", household: [] });
    return current ? [current] : [];
  }, [m]);
  if (!m) {
    return (
      <div className="page page-wide fade-in field-sheet field-sheet-profile">
        <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
          <Link className="btn btn-ghost btn-sm" href="/sangat">
            <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> Sangat
          </Link>
        </div>
        <SimsSurface
          className="empty card card-pad"
          style={{ padding: "60px 30px" }}
        >
          <span className="faint">
            {isError
              ? "Sangat person not found."
              : isLoading
                ? "Loading sangat person…"
                : "Sangat person not found."}
          </span>
        </SimsSurface>
      </div>
    );
  }

  const name = fullName(m.first_name, m.last_name, m.middle_name);
  const householdLabel = householdDisplayLabel({
    surname: surnamesFromMembers([{ last_name: m.last_name }, ...m.household]),
    humanRef: m.family_label,
  });

  return (
    <div className="page page-wide fade-in field-sheet field-sheet-profile">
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
      <SimsSurface
        className="card sangat-profile-header"
        style={{ overflow: "hidden", marginBottom: 20 }}
      >
        <div
          className="sangat-profile-hero"
          style={{
            padding: "24px 28px 20px",
          }}
        >
          <div
            className="row sangat-profile-hero-row"
            style={{ gap: 18, alignItems: "flex-start" }}
          >
            <Avatar
              name={name}
              size={84}
              square
              src={m.is_sevadar ? fileUrl(m.photo_url) : undefined}
              tone="brand"
            />
            <div className="grow" style={{ flex: 1 }}>
              <div className="row" style={{ gap: 10 }}>
                <h1 className="sangat-profile-name">{name}</h1>
                <GenderTag g={m.gender} />
              </div>
              <div
                className="row sangat-profile-meta"
                style={{
                  gap: 14,
                  marginTop: 8,
                  fontSize: 13,
                  flexWrap: "wrap",
                }}
              >
                <span>Sangat ID {displayReference(m.human_ref)}</span>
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
                <Badge kind="gray">
                  {SANGAT_STATUS_LABELS[m.status] ?? m.status}
                </Badge>
              </div>
            </div>
            <div className="row sangat-profile-actions" style={{ gap: 8 }}>
              {canInCentre("audit.read", m.centre_id) && m.human_ref && (
                <Link
                  className="btn btn-sm sangat-profile-action"
                  href={auditLogHref("sangat", m.human_ref)}
                >
                  <Icon name="history" style={{ width: 15, height: 15 }} />{" "}
                  History
                </Link>
              )}
              <Link
                className="btn btn-sm sangat-profile-action"
                href={`/sangat/${m.id}/edit`}
              >
                <Icon name="edit" style={{ width: 15, height: 15 }} /> Edit
              </Link>
              {/* A Pipeline record (seva waitlist) is not counted by
                  is_sevadar, but it already exists, so offering Create
                  sevadar would only end in a duplicate refusal. */}
              {!m.sevadar_id && (
                <Link
                  className="btn btn-sm sangat-profile-action"
                  href={`/sevadars/new?sangat_id=${m.id}`}
                >
                  <Icon name="people" style={{ width: 15, height: 15 }} />{" "}
                  Create sevadar
                </Link>
              )}
              {m.sevadar_id && (
                <Link
                  className="btn btn-sm sangat-profile-action"
                  href={`/sevadars/${m.sevadar_id}`}
                >
                  <Icon name="people" style={{ width: 15, height: 15 }} />{" "}
                  {m.sevadar?.status === "Pipeline"
                    ? "Pipeline profile"
                    : "Sevadar profile"}
                </Link>
              )}
              {canDelete && (
                <SimsActionButton
                  className="btn btn-danger btn-sm"
                  type="button"
                  onClick={() => setShowDelete(true)}
                >
                  <Icon name="trash" style={{ width: 15, height: 15 }} /> Delete
                  permanently
                </SimsActionButton>
              )}
            </div>
          </div>
        </div>
      </SimsSurface>

      {/* body */}
      <div className="sangat-profile-grid">
        <div>
          <h2 className="sec sangat-profile-section-heading">
            Contact details
          </h2>
          <Row label="Title" value={m.title || "—"} />
          <Row label="Full name" value={name} icon="user" />
          {m.preferred_name && (
            <Row label="Preferred name" value={m.preferred_name} />
          )}
          <Row label="Gender" value={m.gender ?? "—"} />
          <Row label="Mobile" value={fmtPhone(m.mobile)} icon="phone" />
          <Row label="Alt. phone" value={fmtPhone(m.alt_phone)} icon="phone" />
          <Row label="Suburb" value={m.suburb ?? "—"} icon="mapPin" />
          <Row label="Postcode" value={m.postcode ?? "—"} />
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
          <Row label="Centre" value={m.centre_name || "—"} icon="mapPin" />
        </div>

        <div>
          <div className="sangat-profile-section-heading">
            <h2 className="sec">Phone-tree form</h2>
          </div>
          <SimsSurface className="card card-pad sangat-profile-file-card">
            <PhoneTreeUpload
              familyId={m.family_id ?? null}
              sangatId={m.id}
              centreId={m.centre_id}
              current={m.phone_tree}
            />
          </SimsSurface>
          <div
            className="row"
            style={{
              justifyContent: "space-between",
              alignItems: "center",
              marginBottom: 11,
            }}
          >
            <h2 className="sec">
              Household
              {householdLabel && " · "}
              {householdLabel &&
                (m.family_id ? (
                  <Link
                    href={`/families/${m.family_id}`}
                    style={{ color: "var(--indigo)" }}
                  >
                    {householdLabel}
                  </Link>
                ) : (
                  householdLabel
                ))}
            </h2>
            <SimsActionButton
              className="btn btn-ghost btn-sm"
              onClick={() => setShowFam((v) => !v)}
            >
              <Icon name="edit" style={{ width: 13, height: 13 }} />{" "}
              {m.family_id ? "Change family" : "Assign family"}
            </SimsActionButton>
          </div>
          {showFam && (
            <SimsSurface className="card card-pad" style={{ marginBottom: 12 }}>
              <div className="col" style={{ gap: 10 }}>
                <div
                  className="row"
                  style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}
                >
                  <FamilySearchCombobox
                    centreId={centreId}
                    value={famChoice}
                    onChange={(familyId) => setFamChoice(familyId)}
                    pinnedFamilies={pinnedFamilies}
                    style={{ flex: 1, minWidth: 200 }}
                  />
                  <SimsActionButton
                    className="btn btn-primary btn-sm"
                    disabled={!famChoice || assignFamily.isPending}
                    onClick={() =>
                      assignFamily.mutate(
                        { family_id: famChoice },
                        {
                          onSuccess: () => {
                            feedback.success("Family assigned");
                            setFamChoice("");
                            setShowFam(false);
                          },
                          onError: () =>
                            feedback.error("Could not assign family"),
                        },
                      )
                    }
                  >
                    Assign
                  </SimsActionButton>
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
                  <SimsActionButton
                    className="btn btn-ghost btn-sm"
                    disabled={assignFamily.isPending || !newSuburb.trim()}
                    onClick={() =>
                      assignFamily.mutate(
                        { suburb: newSuburb.trim() },
                        {
                          onSuccess: () => {
                            feedback.success("New family created");
                            setNewSuburb("");
                            setShowFam(false);
                          },
                          onError: () =>
                            feedback.error("Could not create family"),
                        },
                      )
                    }
                  >
                    <Icon name="plus" style={{ width: 13, height: 13 }} /> New
                  </SimsActionButton>
                </div>
              </div>
            </SimsSurface>
          )}
          {m.household.length === 0 ? (
            <SimsSurface className="card card-pad">
              <p className="faint" style={{ fontSize: 13, margin: 0 }}>
                Not linked to a household, or the only recorded sangat person.
              </p>
            </SimsSurface>
          ) : (
            <SimsSurface className="card" style={{ overflow: "hidden" }}>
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
            </SimsSurface>
          )}
        </div>
      </div>
      <PersonDeleteDialog
        open={showDelete}
        type="SANGAT"
        personId={m.id}
        onOpenChange={setShowDelete}
        onComplete={() => router.push("/sangat")}
      />
    </div>
  );
}
