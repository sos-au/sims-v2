"use client";

/**
 * Settings → Activity log.
 *
 * Bounded, site-scoped audit explorer with selective access evidence on
 * investigative queries and redacted CSV/JSON export (Plan 10 Package 4).
 */
import * as React from "react";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { downloadAuditExport, useAuditLog } from "@/lib/audit-log-api";
import { displayCorrelation } from "@/lib/audit-display";
import { formatDisplayDate, formatDisplayDateTime } from "@/lib/utils";

const inputStyle: React.CSSProperties = {
  height: 34,
  padding: "0 10px",
  borderRadius: 9,
  border: "1px solid var(--line)",
  background: "var(--surface)",
  fontSize: 13,
  color: "var(--ink)",
};

const ENTITY_TYPES = [
  { value: "", label: "All entities" },
  { value: "sevadar", label: "Sevadars" },
  { value: "rotation_proposal", label: "Rotation proposals" },
  { value: "waitlist_entry", label: "Waitlist entries" },
  { value: "qr_credential", label: "QR credentials" },
  { value: "user", label: "Users & roles" },
  { value: "role", label: "Role definitions" },
  { value: "mfa_factor", label: "MFA factors" },
  { value: "file", label: "Protected files" },
  { value: "tour_cycle", label: "Tour cycles" },
  { value: "audit_log_export", label: "Audit exports" },
  { value: "event", label: "Events" },
];

const EVENT_CLASSES = [
  { value: "", label: "All classes" },
  { value: "DOMAIN_CHANGE", label: "Domain change" },
  { value: "CONFIG", label: "Config" },
  { value: "SECURITY_DECISION", label: "Security" },
  { value: "ACCESS_ACTIVITY", label: "Access" },
  { value: "SYSTEM_IMPORT", label: "System / import" },
];

const ACTION_LABEL: Record<string, string> = {
  "user.password_reset": "Password reset",
  "user.password_reset.denied": "Password reset denied",
  "user.create": "User created",
  "user.create.system": "User created by provisioning",
  "user.activate": "User reactivated",
  "user.deactivate": "User deactivated",
  "user.status.denied": "User status change denied",
  "user.role_grant": "Role granted",
  "user.role_grant.denied": "Role grant denied",
  "user.role_grant.system": "Role granted by provisioning",
  "user.role_revoke": "Role revoked",
  "user.role_revoke.denied": "Role revocation denied",
  "user.role_revoke.system": "Role history reconciled",
  "role.reconcile.system": "Role ownership reconciled",
  "role.create": "Custom role created",
  "role.clone": "Role cloned",
  "role.update": "Custom role updated",
  "role.archive": "Custom role archived",
  "user.credential_change": "Credential changed",
  "sangat.create": "Sangat person created",
  "sangat.update": "Sangat person updated",
  "sangat.family_assign": "Sangat family assigned",
  "sangat.photo_set": "Sangat photo set",
  "sangat.photo_clear": "Sangat photo cleared",
  "sevadar.photo_set": "Sevadar photo set",
  "sevadar.photo_clear": "Sevadar photo cleared",
  "family.create": "Family created",
  "family.update": "Family updated",
  "family.phone_tree_upload": "Phone-tree form uploaded",
  "family.phone_tree_replace": "Phone-tree form replaced",
  "family.phone_tree_delete": "Phone-tree form removed",
  "sevadar.create": "Sevadar created",
  "sevadar.register": "Sevadar registered",
  "sevadar.subresource_update": "Sevadar details updated",
  "sevadar.update": "Sevadar updated",
  "attendance.record": "Attendance recorded",
  "attendance.checkout": "Attendance checked out",
  "sangat_attendance.create": "Sangat attendance recorded",
  "sangat_attendance.update": "Sangat attendance updated",
  "waitlist.create": "Waitlist entry created",
  "waitlist.update": "Waitlist entry updated",
  "waitlist.contact_attempt": "Waitlist contact logged",
  "waitlist.remove": "Waitlist entry removed",
  "waitlist.status_update": "Waitlist status",
  "rotation.proposal_action": "Rotation action",
  "rotation.proposal_status": "Rotation status",
  "rotation.proposal_delete": "Rotation proposal deleted",
  "rotation.proposal_bulk_status": "Rotation proposals finalised",
  "rotation.cycle_create": "Rotation cycle created",
  "rotation.cycle_start": "Rotation cycle started",
  "rotation.cycle_confirm": "Rotation cycle confirmed",
  "rotation.cycle_delete": "Rotation cycle deleted",
  "rotation.proposals_generate": "Rotation proposals generated",
  "rotation.proposal_add": "Rotation proposal added",
  "rotation.intake_waitlist": "Waitlist proposals imported",
  "rotation.finalise_all": "Rotation proposals finalised",
  "rotation.proposal_update": "Rotation proposal updated",
  "rotation.feedback_submit": "Rotation feedback submitted",
  "rotation.feedback_upload": "Rotation feedback uploaded",
  "tour.cycle_transition": "Tour transition",
  "tour.eoi_key_rotate": "EOI key rotated",
  "mfa.enrol": "MFA enrolled",
  "mfa.step_up": "MFA step-up",
  "qr_credential.issue": "QR credential issued",
  "qr_credential.restore": "QR credential restored",
  "qr_credential.revoke": "QR credential revoked",
  "qr_credential.expire": "QR credential expired",
  "qr_credential.resolve": "QR credential accepted",
  "qr_credential.resolve_rejected": "QR credential rejected",
  "file.read": "Protected file viewed",
  "file.read.denied": "Protected file view denied",
  "file.read.failed": "Protected file view failed",
  "audit.log.list": "Audit list access",
  "audit.log.export": "Audit exported",
  "audit.log.export.denied": "Audit export denied",
  "audit.log.list.denied": "Audit list denied",
  "reports.allocation.export": "Allocation exported",
  "reports.allocation.export.denied": "Allocation export denied",
  "reports.allocation.export.failed": "Allocation export failed",
  "reports.compliance.export": "Compliance report exported",
  "reports.induction.export": "Induction compliance report exported",
  "reports.induction.export.denied":
    "Induction compliance report export denied",
  "reports.certificate.export": "Certificate compliance report exported",
  "reports.certificate.export.denied":
    "Certificate compliance report export denied",
  "reports.attendance.export": "Attendance report exported",
  "reports.attendance.export.denied": "Attendance report export denied",
  "reports.seva.export": "Seva report exported",
  "reports.seva.export.denied": "Seva report export denied",
  "sevadar.export": "Sevadar list exported",
  "sevadar.export.denied": "Sevadar list export denied",
  "sangat.export": "Sangat list exported",
  "sangat.export.denied": "Sangat list export denied",
  "family.export": "Family list exported",
  "family.export.denied": "Family list export denied",
  "waitlist.export": "Waitlist exported",
  "waitlist.export.denied": "Waitlist export denied",
  "seva.export": "Seva assignments exported",
  "seva.export.denied": "Seva assignment export denied",
  "id_cards.export": "ID-card register exported",
  "id_cards.export.denied": "ID-card register export denied",
  "id_card.issue": "ID card issued",
  "id_card.transition": "ID card status changed",
  "id_card.revoke": "ID card revoked",
  "attendance.export": "Attendance exported",
  "attendance.register.export": "Attendance register exported",
  "attendance.register.export.denied": "Attendance register export denied",
  "rotation.export": "Rotation exported",
  "sangat_attendance.export": "Sangat attendance exported",
  "seva_demand.create": "Seva demand created",
  "seva_demand.update": "Seva demand updated",
  "seva_demand.soft_delete": "Seva demand deleted",
  "seva.create": "Seva created",
  "seva.update": "Seva updated",
  "centre.create": "Centre created",
  "seva_area.create": "Seva area created",
  "seva_area.update": "Seva area updated",
  "event.create": "Event created",
  "event.update": "Event updated",
};

const SOURCES = [
  "",
  "UNKNOWN",
  "API",
  "IMPORT",
  "SYSTEM",
  "MIGRATION",
  "SUPPORT",
];

const PAGE_SIZE = 50;
const MAX_AUDIT_OFFSET = 100_000;

const DATE_FIELDS = new Set([
  "attendance_date",
  "confirmed_at",
  "document_date",
  "end_date",
  "expiry_date",
  "induction_completed_at",
  "opens_at",
  "original_waitlisted_at",
  "seva_continuous_start_date",
  "start_date",
  "target_close_at",
]);
const DATETIME_FIELDS = new Set([
  "attempted_at",
  "created_at",
  "end_time",
  "expires_at",
  "last_attended",
  "removed_at",
  "start_time",
  "updated_at",
]);

function formatAuditValue(
  field: string | null | undefined,
  value: string | null | undefined,
  timeZone?: string,
): string {
  if (!value) return "—";
  if (DATETIME_FIELDS.has(field ?? "")) {
    return formatDisplayDateTime(value, timeZone) ?? value;
  }
  if (DATE_FIELDS.has(field ?? "")) {
    return formatDisplayDate(value.slice(0, 10), timeZone) ?? value;
  }
  return value;
}

function formatEntity(
  entityType: string,
  entityId: string,
  reference?: string | null,
): string {
  if (!reference || reference === entityId) return `${entityType} ${entityId}`;
  return `${entityType} ${reference} (${entityId})`;
}

export default function ActivityLogPage() {
  const { can, isLoading: meLoading } = useCurrentUser();
  const { centre, centreId } = useCentre();
  const [entityType, setEntityType] = React.useState("");
  const [entityId, setEntityId] = React.useState("");
  const [eventClass, setEventClass] = React.useState("");
  const [action, setAction] = React.useState("");
  const [source, setSource] = React.useState("");
  const [correlationId, setCorrelationId] = React.useState("");
  const [paging, setPaging] = React.useState<{
    key: string;
    offset: number;
    snapshotAt?: string;
  }>({ key: "", offset: 0 });
  const [exporting, setExporting] = React.useState<"csv" | "json" | null>(null);
  const [exportError, setExportError] = React.useState<string | null>(null);

  const filterKey = JSON.stringify([
    centreId ?? "",
    entityType,
    entityId,
    eventClass,
    action,
    source,
    correlationId,
  ]);
  const offset = paging.key === filterKey ? paging.offset : 0;
  const snapshotAt = paging.key === filterKey ? paging.snapshotAt : undefined;

  const { data, isError, isLoading } = useAuditLog({
    centreId,
    entityType,
    entityId: entityId || undefined,
    eventClass: eventClass || undefined,
    action: action || undefined,
    source: source || undefined,
    correlationId: correlationId || undefined,
    limit: PAGE_SIZE,
    offset,
    snapshotAt,
    enabled: !meLoading && can("audit.read"),
  });

  const setOffset = (next: number) =>
    setPaging((current) => ({
      key: filterKey,
      offset: next,
      snapshotAt:
        current.key === filterKey ? current.snapshotAt : data?.snapshot_at,
    }));

  if (meLoading) return null;

  if (!can("audit.read")) {
    return (
      <div
        className="card card-pad"
        style={{ maxWidth: 520, margin: "40px auto", textAlign: "center" }}
      >
        <Icon
          name="settings"
          style={{ width: 28, height: 28, color: "var(--ink-faint)" }}
        />
        <h1 style={{ fontSize: 18, fontWeight: 800, marginTop: 10 }}>
          Not authorized
        </h1>
        <p className="faint" style={{ marginTop: 6 }}>
          You need the <code>audit.read</code> permission to view the activity
          log.
        </p>
      </div>
    );
  }

  const items = data?.items ?? [];
  const total = data?.total ?? 0;
  const page = Math.floor(offset / PAGE_SIZE) + 1;
  const pageCount = Math.max(
    1,
    Math.min(
      Math.ceil(total / PAGE_SIZE),
      Math.floor(MAX_AUDIT_OFFSET / PAGE_SIZE) + 1,
    ),
  );
  const offsetLimitReached =
    offset >= MAX_AUDIT_OFFSET && total > offset + items.length;

  async function onExport(format: "csv" | "json") {
    setExportError(null);
    setExporting(format);
    try {
      await downloadAuditExport({
        centreId,
        entityType,
        entityId: entityId || undefined,
        eventClass: eventClass || undefined,
        action: action || undefined,
        source: source || undefined,
        correlationId: correlationId || undefined,
        format,
        limit: 500,
      });
    } catch {
      setExportError("Export failed. Try again or narrow the filters.");
    } finally {
      setExporting(null);
    }
  }

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">Settings</div>
          <h1 className="title">Activity log</h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            Site-scoped change history with redacted evidence export
          </p>
        </div>
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <button
            type="button"
            className="btn"
            disabled={!!exporting}
            onClick={() => void onExport("csv")}
          >
            {exporting === "csv" ? "Exporting…" : "Export CSV"}
          </button>
          <button
            type="button"
            className="btn"
            disabled={!!exporting}
            onClick={() => void onExport("json")}
          >
            {exporting === "json" ? "Exporting…" : "Export JSON"}
          </button>
        </div>
      </div>

      {exportError && (
        <p
          className="faint"
          style={{ color: "var(--danger)", marginBottom: 12 }}
        >
          {exportError}
        </p>
      )}

      {isError && (
        <p
          className="faint"
          style={{ color: "var(--danger)", marginBottom: 12 }}
        >
          Activity log could not load. Narrow filters and try again.
        </p>
      )}

      <div className="card card-pad" style={{ marginBottom: 18 }}>
        <div
          className="row"
          style={{ gap: 10, flexWrap: "wrap", alignItems: "center" }}
        >
          <select
            aria-label="Filter by entity type"
            style={inputStyle}
            value={entityType}
            onChange={(e) => setEntityType(e.target.value)}
          >
            {ENTITY_TYPES.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by event class"
            style={inputStyle}
            value={eventClass}
            onChange={(e) => setEventClass(e.target.value)}
          >
            {EVENT_CLASSES.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by action"
            style={inputStyle}
            value={action}
            onChange={(e) => setAction(e.target.value)}
          >
            <option value="">All actions</option>
            {Object.entries(ACTION_LABEL).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by source"
            style={inputStyle}
            value={source}
            onChange={(e) => setSource(e.target.value)}
          >
            <option value="">All sources</option>
            {SOURCES.filter(Boolean).map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
          <input
            type="text"
            aria-label="Filter by entity ID"
            placeholder="Filter by entity ID"
            style={{ ...inputStyle, width: 260 }}
            value={entityId}
            maxLength={36}
            onChange={(e) => setEntityId(e.target.value)}
          />
          <input
            type="text"
            aria-label="Filter by correlation ID"
            placeholder="Filter by correlation ID"
            style={{ ...inputStyle, width: 260 }}
            value={correlationId}
            maxLength={64}
            onChange={(e) => setCorrelationId(e.target.value)}
          />
          <span className="faint" style={{ fontSize: 12 }}>
            {total} event{total === 1 ? "" : "s"}
          </span>
        </div>
      </div>

      <div className="card" style={{ overflowX: "auto" }}>
        <table className="tbl">
          <thead>
            <tr>
              <th>When</th>
              <th>Entity</th>
              <th>Action</th>
              <th>Class</th>
              <th>Source</th>
              <th>Field</th>
              <th>Old</th>
              <th>New</th>
              <th>Reason</th>
              <th>Correlation</th>
              <th>By</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={11} className="faint" style={{ padding: 16 }}>
                  Loading…
                </td>
              </tr>
            )}
            {!isLoading && !isError && items.length === 0 && (
              <tr>
                <td colSpan={11} className="faint" style={{ padding: 16 }}>
                  No activity recorded yet.
                </td>
              </tr>
            )}
            {items.map((it) => (
              <tr key={it.id}>
                <td className="faint">
                  {formatDisplayDateTime(it.created_at, centre?.timezone) ??
                    "—"}
                </td>
                <td>
                  {formatEntity(
                    it.entity_type,
                    it.entity_id,
                    it.entity_reference,
                  )}
                </td>
                <td>{ACTION_LABEL[it.action] ?? it.action}</td>
                <td className="faint">{it.event_class}</td>
                <td className="faint">{it.source}</td>
                <td>{it.field ?? "—"}</td>
                <td className="faint">
                  {formatAuditValue(it.field, it.old_value, centre?.timezone)}
                </td>
                <td>
                  {formatAuditValue(it.field, it.new_value, centre?.timezone)}
                </td>
                <td className="faint">{it.reason ?? "—"}</td>
                <td className="faint">
                  {displayCorrelation(it.correlation_id)}
                </td>
                <td>{it.actor_name || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {offsetLimitReached && (
        <p className="faint" style={{ marginTop: 12 }} role="status">
          Results are capped at 100,050 rows. Narrow filters to view older
          activity.
        </p>
      )}

      <div
        className="row"
        style={{
          gap: 10,
          marginTop: 12,
          justifyContent: "flex-end",
          alignItems: "center",
        }}
      >
        <span className="faint" style={{ fontSize: 12 }}>
          Page {page} of {pageCount}
        </span>
        <button
          type="button"
          className="btn"
          disabled={offset <= 0 || isLoading}
          onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
        >
          Previous
        </button>
        <button
          type="button"
          className="btn"
          disabled={
            offset >= MAX_AUDIT_OFFSET ||
            offset + PAGE_SIZE >= total ||
            isLoading
          }
          onClick={() =>
            setOffset(Math.min(MAX_AUDIT_OFFSET, offset + PAGE_SIZE))
          }
        >
          Next
        </button>
      </div>
    </div>
  );
}
