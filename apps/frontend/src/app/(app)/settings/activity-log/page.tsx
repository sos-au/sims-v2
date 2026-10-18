"use client";

/**
 * Settings → Activity log.
 *
 * Bounded, site-scoped audit explorer with selective access evidence on
 * investigative queries and redacted CSV/JSON export (Plan 10 Package 4).
 */
import * as React from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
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
  { value: "sangat", label: "Sangat" },
  { value: "family", label: "Families" },
  { value: "sevadar_attendance", label: "Sevadar attendance" },
  { value: "sangat_attendance", label: "Sangat attendance" },
  { value: "waitlist_entry", label: "Waitlist entries" },
  { value: "rotation_proposal", label: "Rotation proposals" },
  { value: "rotation_cycle", label: "Rotation cycles" },
  { value: "tour_cycle", label: "Tour cycles" },
  { value: "tour_eoi_sync", label: "Tour EOI syncs" },
  { value: "seva_demand", label: "Seva demand" },
  { value: "seva", label: "Seva assignments" },
  { value: "seva_area", label: "Seva areas" },
  { value: "centre", label: "Centres" },
  { value: "id_card", label: "ID cards" },
  { value: "certificate_type", label: "Certificate types" },
  { value: "sevadar_document_type", label: "Document types" },
  { value: "qr_credential", label: "QR credentials" },
  { value: "user", label: "Users & roles" },
  { value: "role", label: "Role definitions" },
  { value: "mfa_factor", label: "MFA factors" },
  { value: "file", label: "Protected files" },
  { value: "event", label: "Events" },
  { value: "audit_log_export", label: "Audit exports" },
];

const ENTITY_TYPE_LABEL: Record<string, string> = Object.fromEntries(
  ENTITY_TYPES.filter((t) => t.value).map((t) => [t.value, t.label]),
);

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
  "attendance.void": "Attendance voided",
  "attendance.correct": "Attendance corrected",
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
  "tour_eoi.sync_manual": "Tour EOIs refreshed",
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
  "certificate_type.create": "Certificate type created",
  "certificate_type.update": "Certificate type updated",
  "document_type.create": "Document type created",
  "document_type.update": "Document type updated",
  "auth.login": "Signed in",
  "auth.logout": "Signed out",
  "user.password_self_change": "Password changed (self-service)",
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

function formatEntity(entityType: string, reference?: string | null): string {
  return `${entityType} ${reference ?? "Reference unavailable"}`;
}

export default function ActivityLogPage() {
  const search = useSearchParams();
  // A record's "History" / "Audit trail" link lands here with
  // ?entity_type=&entity_reference= (see auditLogHref in lib/audit-display.ts).
  // Keying the inner view by the incoming scope forces a clean remount
  // (fresh filter state) if the user follows a "History" link for a
  // *different* record while this page is already open — Next's app router
  // otherwise keeps this page instance mounted across such navigations.
  const key = `${search.get("entity_type") ?? ""}:${search.get("entity_reference") ?? ""}:${search.get("entity_id") ? "legacy" : ""}`;
  return <ActivityLogView key={key} />;
}

function ActivityLogView() {
  const { can, isLoading: meLoading } = useCurrentUser();
  const { centre, centres, centreId } = useCentre();
  const search = useSearchParams();
  const scopedEntityType = search.get("entity_type") ?? "";
  const legacyEntityId = search.get("entity_id");
  const scopedEntityReference = search.get("entity_reference") ?? "";
  const isRecordScoped = Boolean(scopedEntityType && scopedEntityReference);
  const hasLegacyScope = Boolean(legacyEntityId);
  const requestedCentreId = search.get("centre_id");
  const auditCentreId =
    isRecordScoped && !requestedCentreId ? null : requestedCentreId || centreId;
  const auditCentre =
    centres.find((item) => item.id === auditCentreId) ?? centre;

  // A record's "History" / "Audit trail" link lands here with
  // ?entity_type=&entity_reference= (see auditLogHref in lib/audit-display.ts).
  // When both are present the view is locked to that one record — the
  // entity-type/entity-reference controls become a fixed banner instead of editable
  // filters, so the scope can't be silently broadened by mistake. Leaving the
  // record-scoped view is an explicit action ("View all activity"), not the
  // default.
  const [entityType, setEntityType] = React.useState(scopedEntityType);
  const [entityReference, setEntityReference] = React.useState(
    scopedEntityReference,
  );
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
    auditCentreId ?? "",
    entityType,
    entityReference,
    eventClass,
    action,
    source,
    correlationId,
  ]);
  const offset = paging.key === filterKey ? paging.offset : 0;
  const snapshotAt = paging.key === filterKey ? paging.snapshotAt : undefined;

  const { data, isError, isLoading } = useAuditLog({
    centreId: auditCentreId,
    entityType,
    entityReference: entityReference || undefined,
    eventClass: eventClass || undefined,
    action: action || undefined,
    source: source || undefined,
    correlationId: correlationId || undefined,
    limit: PAGE_SIZE,
    offset,
    snapshotAt,
    enabled: !meLoading && can("audit.read") && !hasLegacyScope,
  });

  const setOffset = (next: number) =>
    setPaging((current) => ({
      key: filterKey,
      offset: next,
      snapshotAt:
        current.key === filterKey ? current.snapshotAt : data?.snapshot_at,
    }));

  function clearAllFilters() {
    if (!isRecordScoped) {
      setEntityType("");
      setEntityReference("");
    }
    setEventClass("");
    setAction("");
    setSource("");
    setCorrelationId("");
    setPaging({ key: "", offset: 0 });
  }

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

  if (hasLegacyScope) {
    return (
      <div
        className="card card-pad"
        style={{ maxWidth: 620, margin: "40px auto" }}
      >
        <h1 style={{ fontSize: 18, fontWeight: 800 }}>History link expired</h1>
        <p className="faint" style={{ marginTop: 8 }}>
          Open History again from its record page to use its current human
          reference.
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
        centreId: auditCentreId,
        entityType,
        entityReference: entityReference || undefined,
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
          <h1 className="title">
            {isRecordScoped ? "Record history" : "Activity log"}
          </h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            {isRecordScoped
              ? `Change history for this ${
                  ENTITY_TYPE_LABEL[scopedEntityType]?.replace(/s$/, "") ??
                  scopedEntityType
                } record`
              : "Site-scoped change history with redacted evidence export"}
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
        {isRecordScoped && (
          <div
            className="row"
            style={{
              gap: 10,
              alignItems: "center",
              justifyContent: "space-between",
              marginBottom: 12,
              paddingBottom: 12,
              borderBottom: "1px solid var(--line)",
            }}
          >
            <span style={{ fontSize: 13 }}>
              Showing history for{" "}
              <strong>
                {ENTITY_TYPE_LABEL[scopedEntityType] ?? scopedEntityType}
              </strong>{" "}
              <span className="faint">
                {items[0]?.entity_reference ??
                  scopedEntityReference ??
                  "Reference unavailable"}
              </span>
            </span>
            <Link
              className="btn btn-ghost btn-sm"
              href="/settings/activity-log"
            >
              View all activity
            </Link>
          </div>
        )}
        <div
          className="row"
          style={{ gap: 10, flexWrap: "wrap", alignItems: "center" }}
        >
          <select
            aria-label="Filter by entity type"
            style={inputStyle}
            value={entityType}
            disabled={isRecordScoped}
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
            aria-label="Filter by human reference"
            placeholder="Filter by human reference"
            style={{ ...inputStyle, width: 260 }}
            value={entityReference}
            maxLength={255}
            disabled={isRecordScoped}
            onChange={(e) => setEntityReference(e.target.value)}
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
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={clearAllFilters}
          >
            Clear All
          </button>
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
            {items.map((it, index) => (
              <tr key={`${it.created_at}-${index}`}>
                <td className="faint">
                  {formatDisplayDateTime(
                    it.created_at,
                    auditCentre?.timezone,
                  ) ?? "—"}
                </td>
                <td>{formatEntity(it.entity_type, it.entity_reference)}</td>
                <td>{ACTION_LABEL[it.action] ?? it.action}</td>
                <td className="faint">{it.event_class}</td>
                <td className="faint">{it.source}</td>
                <td>{it.field ?? "—"}</td>
                <td className="faint">
                  {formatAuditValue(
                    it.field,
                    it.old_value,
                    auditCentre?.timezone,
                  )}
                </td>
                <td>
                  {formatAuditValue(
                    it.field,
                    it.new_value,
                    auditCentre?.timezone,
                  )}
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
