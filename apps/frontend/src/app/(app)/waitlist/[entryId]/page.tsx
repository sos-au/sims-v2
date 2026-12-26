"use client";

/**
 * Waitlist entry detail — FULL PAGE. Replaces the old behaviour of jumping
 * straight to sangat profile. Shows waitlist/sangat summary, an
 * assigned-caller picker, a contact-attempt logger, and a contact-log timeline.
 */
import {
  ActionButton as SimsActionButton,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { auditLogHref } from "@/lib/audit-display";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  Avatar,
  Badge,
  GenderTag,
  fullName,
  inputStyle,
} from "@/components/primitives";
import { fileUrl } from "@/lib/api";
import {
  useCallers,
  useLogContactAttempt,
  useUpdateWaitlistEntry,
  useWaitlistEntry,
  type WaitlistPatch,
} from "@/lib/waitlist-api";
import type {
  ContactAttempt,
  ContactMethod,
  ContactPreference,
  WaitlistDetail,
} from "@/lib/api-types";
import { formatDisplayDate, getTodayIsoDate } from "@/lib/utils";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";

const statusKind: Record<string, "ok" | "warn" | "indigo" | "gray"> = {
  WAITING: "indigo",
  CONTACTED: "ok",
  ACCEPTED: "ok",
  DECLINED: "gray",
  REMOVED: "gray",
};

function statusLabel(s: string) {
  return s
    .toLowerCase()
    .replace(/_/g, " ")
    .replace(/^\w/, (c) => c.toUpperCase());
}

// Segmented control labels <-> API ContactMethod enum
const METHODS: { label: string; value: ContactMethod }[] = [
  { label: "Call", value: "CALL" },
  { label: "SMS", value: "SMS" },
  { label: "Email", value: "EMAIL" },
  { label: "In person", value: "IN_PERSON" },
];
const METHOD_LABEL: Record<ContactMethod, string> = {
  CALL: "Call",
  SMS: "SMS",
  EMAIL: "Email",
  IN_PERSON: "In person",
};

const TRANSPORT_LABEL: Record<string, string> = {
  OWN_CAR: "Own car",
  PUBLIC: "Public transport",
  CARPOOL: "Carpool",
  BUS: "Bus",
  OTHER: "Other",
};

export default function WaitlistDetailPage() {
  const params = useParams<{ entryId: string }>();
  const { data: w, isLoading, isError } = useWaitlistEntry(params.entryId);
  const update = useUpdateWaitlistEntry(params.entryId);
  const { canInCentre } = useCurrentUser();
  const [statusAction, setStatusAction] = React.useState<
    "remove" | "restore" | null
  >(null);

  if (!w) {
    return (
      <div className="page page-wide fade-in field-sheet field-sheet-profile">
        <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
          <Link className="btn btn-ghost btn-sm" href="/waitlist">
            <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> Waitlist
          </Link>
        </div>
        <SimsSurface
          className="empty card card-pad"
          style={{ padding: "60px 30px" }}
        >
          <span className="faint">
            {isError
              ? "Waitlist entry not found."
              : isLoading
                ? "Loading…"
                : "Waitlist entry not found."}
          </span>
        </SimsSurface>
      </div>
    );
  }
  async function confirmStatus() {
    if (!statusAction) return;
    const nextStatus = statusAction === "remove" ? "REMOVED" : "WAITING";
    await update.mutateAsync({ status: nextStatus });
    feedback.success(
      statusAction === "remove"
        ? `${name} removed from the waitlist`
        : `${name} restored to the waitlist`,
    );
  }

  const name = fullName(w.first_name, w.last_name);
  const closed = w.status === "REMOVED";
  const age = w.birth_year
    ? Number(getTodayIsoDate().slice(0, 4)) - w.birth_year
    : null;

  return (
    <div className="page page-wide fade-in field-sheet field-sheet-profile wl-detail">
      {/* breadcrumb */}
      <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
        <Link className="btn btn-ghost btn-sm" href="/waitlist">
          <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> Waitlist
        </Link>
        <span className="faint">/</span>
        <span className="muted" style={{ fontWeight: 600 }}>
          {name}
        </span>
      </div>

      {/* header band */}
      <SimsSurface
        className="card wl-detail-header"
        style={{ overflow: "hidden", marginBottom: 20 }}
      >
        <div
          className="wl-detail-hero"
          style={{
            padding: "24px 28px",
          }}
        >
          <div
            className="row"
            style={{ gap: 18, alignItems: "flex-start", flexWrap: "wrap" }}
          >
            <Avatar name={name} size={76} square src={fileUrl(w.photo_url)} />
            <div className="grow" style={{ flex: 1 }}>
              <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
                <h1 className="wl-detail-name">{name}</h1>
                <GenderTag g={w.gender} />
                {w.mobile ? (
                  <span
                    className="row wl-detail-muted"
                    style={{ fontWeight: 700 }}
                  >
                    <Icon name="phone" style={{ width: 14, height: 14 }} />
                    {w.mobile}
                  </span>
                ) : (
                  <span className="row wl-detail-muted">
                    <Icon name="phone" style={{ width: 13, height: 13 }} /> No
                    phone on file
                  </span>
                )}
                {w.suburb && (
                  <span className="row wl-detail-muted">
                    <Icon name="mapPin" style={{ width: 14, height: 14 }} />{" "}
                    {w.suburb}
                  </span>
                )}
              </div>
              <div className="row wl-detail-meta">
                <span>Waitlist position #{w.position}</span>
                {age != null && (
                  <>
                    <span>·</span>
                    <span>Age {age}</span>
                  </>
                )}
                {w.original_waitlisted_at && (
                  <>
                    <span>·</span>
                    <span>
                      Added {formatDisplayDate(w.original_waitlisted_at) ?? "—"}
                    </span>
                  </>
                )}
                {closed && w.removed_at && (
                  <>
                    <span>·</span>
                    <span>
                      Removed {formatDisplayDate(w.removed_at) ?? "—"}
                    </span>
                  </>
                )}
              </div>
              <div className="row" style={{ gap: 8, marginTop: 14 }}>
                <Badge kind={statusKind[w.status] ?? "gray"}>
                  {statusLabel(w.status)}
                </Badge>
                {w.is_sevadar ? (
                  <Badge kind="gray" dot="var(--indigo)">
                    Sevadar
                  </Badge>
                ) : (
                  <Badge kind="gray" dot="var(--ink-faint)">
                    Community sangat
                  </Badge>
                )}
              </div>
            </div>
            <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
              {canInCentre("audit.read", w.centre_id) &&
                w.sangat_human_ref &&
                w.waitlist_type_code && (
                  <Link
                    className="btn btn-sm wl-detail-action"
                    href={auditLogHref(
                      "waitlist_entry",
                      `${w.sangat_human_ref}/${w.waitlist_type_code}`,
                    )}
                  >
                    <Icon name="history" style={{ width: 15, height: 15 }} />{" "}
                    History
                  </Link>
                )}
              <Link
                href={`/sangat/${w.sangat_id}`}
                className="btn btn-sm wl-detail-action"
              >
                <Icon name="user" style={{ width: 15, height: 15 }} /> View
                sangat profile
              </Link>
              {/* is_sevadar excludes only Pipeline, so a linked record that
                  does not count as a sevadar is the waitlist Pipeline profile. */}
              {w.sevadar_id && (
                <Link
                  href={`/sevadars/${w.sevadar_id}?from=${encodeURIComponent(
                    `/waitlist/${w.id}`,
                  )}&fromLabel=Waitlist`}
                  className="btn btn-sm wl-detail-action"
                >
                  <Icon name="people" style={{ width: 15, height: 15 }} />{" "}
                  {w.is_sevadar ? "Sevadar profile" : "Pipeline profile"}
                </Link>
              )}
              {!closed ? (
                <SimsActionButton
                  onClick={() => setStatusAction("remove")}
                  disabled={update.isPending}
                  className="btn btn-sm wl-detail-danger"
                >
                  <Icon name="x" style={{ width: 15, height: 15 }} /> Remove
                  from waitlist
                </SimsActionButton>
              ) : (
                <SimsActionButton
                  onClick={() => setStatusAction("restore")}
                  disabled={update.isPending}
                  className="btn btn-sm wl-detail-restore"
                >
                  <Icon name="check" style={{ width: 15, height: 15 }} />{" "}
                  Restore to waitlist
                </SimsActionButton>
              )}
            </div>
          </div>
        </div>
      </SimsSurface>

      {/* summary grid — editable inline */}
      <EditableSummary w={w} />

      {/* two-column body: caller + log form on the left, timeline on the right */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 28 }}>
        <div>
          <AssignedCaller w={w} />
          <LogAttempt entryId={w.id} />
        </div>
        <div>
          <ContactLog attempts={w.contact_attempts} />
        </div>
      </div>
      <ConfirmDialog
        open={statusAction !== null}
        onOpenChange={(nextOpen) => {
          if (!nextOpen) setStatusAction(null);
        }}
        title={
          statusAction === "remove"
            ? "Remove from waitlist?"
            : "Restore to waitlist?"
        }
        description={
          statusAction === "remove"
            ? `Remove ${name} from the active waitlist?`
            : `Restore ${name} to the active waitlist?`
        }
        confirmLabel={
          statusAction === "remove" ? "Remove entry" : "Restore entry"
        }
        destructive={statusAction === "remove"}
        pending={update.isPending}
        onConfirm={confirmStatus}
      />
    </div>
  );
}

function KV({
  label,
  value,
  good,
}: {
  label: string;
  value: React.ReactNode;
  good?: boolean;
}) {
  return (
    <SimsSurface className="card card-pad" style={{ padding: "11px 14px" }}>
      <div
        className="faint"
        style={{ fontSize: 11.5, fontWeight: 700, textTransform: "uppercase" }}
      >
        {label}
      </div>
      <div className="row" style={{ gap: 6, marginTop: 4 }}>
        {good !== undefined && (
          <span
            className="badge-dot"
            style={{
              background: good ? "var(--ok)" : "var(--ink-faint)",
              width: 8,
              height: 8,
            }}
          />
        )}
        <span style={{ fontSize: 13.5, fontWeight: 600, color: "var(--ink)" }}>
          {value}
        </span>
      </div>
    </SimsSurface>
  );
}

function SectionTitle({ children }: { children: React.ReactNode }) {
  return (
    <h3
      style={{
        fontSize: 13,
        fontWeight: 700,
        margin: "0 0 10px",
        color: "var(--ink-soft)",
      }}
    >
      {children}
    </h3>
  );
}

function EditCell({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <SimsSurface className="card card-pad" style={{ padding: "11px 14px" }}>
      <div
        className="faint"
        style={{
          fontSize: 11.5,
          fontWeight: 700,
          textTransform: "uppercase",
          marginBottom: 7,
        }}
      >
        {label}
      </div>
      {children}
    </SimsSurface>
  );
}

function YesNo({
  value,
  onChange,
}: {
  value: boolean | null;
  onChange: (v: boolean) => void;
}) {
  return (
    <div className="seg" style={{ padding: 2 }}>
      <button
        className={value === true ? "on" : ""}
        style={{ padding: "4px 14px" }}
        onClick={() => onChange(true)}
      >
        Yes
      </button>
      <button
        className={value === false ? "on" : ""}
        style={{ padding: "4px 14px" }}
        onClick={() => onChange(false)}
      >
        No
      </button>
    </div>
  );
}

/** Summary fields, editable inline — each control PATCHes the entry directly. */
function EditableSummary({ w }: { w: WaitlistDetail }) {
  const update = useUpdateWaitlistEntry(w.id);
  const patch = (body: WaitlistPatch) => update.mutate(body);

  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))",
        gap: 12,
        marginBottom: 24,
      }}
    >
      <EditCell label="Wednesday available">
        <YesNo
          value={w.wednesday_available}
          onChange={(v) => patch({ wednesday_available: v })}
        />
      </EditCell>
      <EditCell label="Available now">
        <YesNo
          value={w.is_available}
          onChange={(v) => patch({ is_available: v })}
        />
      </EditCell>
      <EditCell label="Transport">
        <select
          value={w.transport_mode ?? ""}
          onChange={(e) => patch({ transport_mode: e.target.value || null })}
          style={inputStyle}
        >
          <option value="">—</option>
          {Object.entries(TRANSPORT_LABEL).map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </select>
      </EditCell>
      <EditCell label="Family arrangement">
        <FamilyArrangementInput
          key={w.family_arrangement ?? ""}
          initialValue={w.family_arrangement ?? ""}
          onSave={(family) => {
            if (family !== (w.family_arrangement ?? "")) {
              patch({ family_arrangement: family || null });
            }
          }}
        />
      </EditCell>
      <EditCell label="Planned leave (6m)">
        <YesNo
          value={w.planned_leave_6m}
          onChange={(v) => patch({ planned_leave_6m: v })}
        />
      </EditCell>
      <EditCell label="Contact preference">
        <select
          value={w.contact_preference ?? "UNSPECIFIED"}
          onChange={(e) =>
            patch({
              contact_preference: e.target.value as ContactPreference,
            })
          }
          style={inputStyle}
        >
          <option value="UNSPECIFIED">Not specified</option>
          <option value="YES">Yes</option>
          <option value="NO">No</option>
        </select>
      </EditCell>
      <KV
        label="Added date"
        value={formatDisplayDate(w.original_waitlisted_at) ?? "—"}
      />
    </div>
  );
}

function FamilyArrangementInput({
  initialValue,
  onSave,
}: {
  initialValue: string;
  onSave: (value: string) => void;
}) {
  const [family, setFamily] = React.useState(initialValue);
  return (
    <input
      value={family}
      onChange={(e) => setFamily(e.target.value)}
      onBlur={() => onSave(family)}
      placeholder="—"
      style={inputStyle}
    />
  );
}

function AssignedCaller({ w }: { w: WaitlistDetail }) {
  const { data: callers = [] } = useCallers(w.centre_id);
  const update = useUpdateWaitlistEntry(w.id);
  const assignedId = w.assigned_caller?.id ?? null;

  const pick = (id: string) => {
    if (update.isPending) return;
    // Clicking the already-assigned caller clears the assignment.
    const next = id === assignedId ? null : id;
    update.mutate(
      { assigned_caller_id: next },
      {
        onSuccess: () =>
          feedback.success(next ? "Caller assigned" : "Caller unassigned"),
        onError: () => feedback.error("Could not update the assigned caller"),
      },
    );
  };

  return (
    <div style={{ marginBottom: 22 }}>
      <SectionTitle>Assigned caller</SectionTitle>
      {callers.length === 0 ? (
        <p className="faint" style={{ fontSize: 13, margin: 0 }}>
          No callers available yet.
        </p>
      ) : (
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          {callers.map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => pick(c.id)}
              className={"chip" + (c.id === assignedId ? " on" : "")}
              disabled={update.isPending}
            >
              <Avatar name={c.name} size={20} /> {c.name}
            </button>
          ))}
        </div>
      )}
      <p className="faint" style={{ fontSize: 12, marginTop: 9 }}>
        Multiple callers may be assigned across sangat person&apos;s time on the
        waitlist.
      </p>
    </div>
  );
}

function LogAttempt({ entryId }: { entryId: string }) {
  const [method, setMethod] = React.useState<ContactMethod>("CALL");
  const [note, setNote] = React.useState("");
  const log = useLogContactAttempt(entryId);

  const submit = () => {
    if (log.isPending) return;
    const trimmed = note.trim();
    log.mutate(
      { method, notes: trimmed || null },
      {
        onSuccess: () => {
          setNote("");
          feedback.success("Contact attempt logged");
        },
        onError: () => feedback.error("Could not log the contact attempt"),
      },
    );
  };

  return (
    <div style={{ marginBottom: 18 }}>
      <SectionTitle>Log a contact attempt</SectionTitle>
      <SimsSurface className="card card-pad" style={{ padding: 14 }}>
        <div className="seg" style={{ marginBottom: 10 }}>
          {METHODS.map((m) => (
            <button
              key={m.value}
              type="button"
              className={method === m.value ? "on" : ""}
              onClick={() => setMethod(m.value)}
            >
              {m.label}
            </button>
          ))}
        </div>
        <textarea
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="What happened on this attempt?"
          style={{ ...inputStyle, minHeight: 64, resize: "vertical" }}
        />
        <div
          className="row"
          style={{ justifyContent: "flex-end", marginTop: 10 }}
        >
          <SimsActionButton
            className="btn btn-primary btn-sm"
            onClick={submit}
            disabled={log.isPending}
          >
            <Icon name="plus" style={{ width: 15, height: 15 }} />{" "}
            {log.isPending ? "Adding…" : "Add to log"}
          </SimsActionButton>
        </div>
      </SimsSurface>
    </div>
  );
}

function ContactLog({ attempts }: { attempts: ContactAttempt[] }) {
  return (
    <div>
      <SectionTitle>
        Contact log <span className="faint">({attempts.length})</span>
      </SectionTitle>
      {attempts.length === 0 ? (
        <SimsSurface className="card card-pad">
          <p className="faint" style={{ fontSize: 13, margin: 0 }}>
            No contact attempts logged yet. Use the form to record the first
            one.
          </p>
        </SimsSurface>
      ) : (
        <div style={{ position: "relative", paddingLeft: 24 }}>
          <div
            style={{
              position: "absolute",
              left: 5,
              top: 6,
              bottom: 10,
              width: 2,
              background: "var(--line)",
            }}
          />
          {attempts.map((a, i) => (
            <div key={a.id} style={{ position: "relative", marginBottom: 14 }}>
              <span
                style={{
                  position: "absolute",
                  left: -24,
                  top: 3,
                  width: 12,
                  height: 12,
                  borderRadius: "50%",
                  background: i === 0 ? "var(--indigo)" : "var(--surface)",
                  border: "2px solid var(--indigo)",
                }}
              />
              <SimsSurface
                className="card card-pad"
                style={{ padding: "11px 14px" }}
              >
                <div
                  className="row"
                  style={{ justifyContent: "space-between", marginBottom: 4 }}
                >
                  <span
                    className="row"
                    style={{ gap: 7, fontSize: 12.5, fontWeight: 700 }}
                  >
                    <Badge kind="gray">
                      {a.method ? METHOD_LABEL[a.method] : "Contact"}
                    </Badge>
                    {a.by_name ?? "Unknown"}
                  </span>
                  <span className="faint" style={{ fontSize: 12 }}>
                    {formatDisplayDate(a.attempted_at) ?? "—"}
                  </span>
                </div>
                {a.notes ? (
                  <p
                    style={{
                      margin: 0,
                      fontSize: 13,
                      color: "var(--ink-soft)",
                      lineHeight: 1.5,
                    }}
                  >
                    {a.notes}
                  </p>
                ) : (
                  <p
                    className="faint"
                    style={{ margin: 0, fontSize: 12.5, fontStyle: "italic" }}
                  >
                    No note recorded.
                  </p>
                )}
              </SimsSurface>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
