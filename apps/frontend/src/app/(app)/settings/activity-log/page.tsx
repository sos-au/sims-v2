"use client";

/**
 * Settings → Activity log.
 *
 * Read-only history of changes across entities (sevadars, rotation proposals,
 * waitlist entries, user roles, QR credential lifecycle) — filterable by
 * entity type and centre. Gated by the `audit.read` permission.
 */
import * as React from "react";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { useAuditLog } from "@/lib/audit-log-api";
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
];

const ACTION_LABEL: Record<string, string> = {
  update: "Updated",
  grant: "Role granted",
  revoke: "Role revoked",
  "qr_code.regenerate": "QR regenerated",
  "qr_code.revert": "QR reverted",
  "qr_credential.issue": "QR issued",
  "qr_credential.restore": "QR restored",
  "qr_credential.revoke": "QR revoked",
  "qr_credential.expire": "QR expired",
  "qr_credential.resolve": "QR resolved",
  "qr_credential.resolve_rejected": "QR rejected",
};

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

export default function ActivityLogPage() {
  const { can, isLoading: meLoading } = useCurrentUser();
  const { centre, centreId } = useCentre();
  const [entityType, setEntityType] = React.useState("");
  const [entityId, setEntityId] = React.useState("");

  const { data, isLoading } = useAuditLog({
    centreId,
    entityType,
    entityId: entityId || undefined,
  });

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

  return (
    <div className="page fade-in">
      <div className="page-head">
        <div>
          <div className="eyebrow">Settings</div>
          <h1 className="title">Activity log</h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            Who changed what, and when
          </p>
        </div>
      </div>

      <div className="card card-pad" style={{ marginBottom: 18 }}>
        <div
          className="row"
          style={{ gap: 10, flexWrap: "wrap", alignItems: "center" }}
        >
          <select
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
          <input
            type="text"
            placeholder="Filter by entity ID"
            style={{ ...inputStyle, width: 260 }}
            value={entityId}
            onChange={(e) => setEntityId(e.target.value)}
          />
        </div>
      </div>

      <div className="card" style={{ overflowX: "auto" }}>
        <table className="tbl">
          <thead>
            <tr>
              <th>When</th>
              <th>Entity</th>
              <th>Action</th>
              <th>Field</th>
              <th>Old value</th>
              <th>New value</th>
              <th>By</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={7} className="faint" style={{ padding: 16 }}>
                  Loading…
                </td>
              </tr>
            )}
            {!isLoading && items.length === 0 && (
              <tr>
                <td colSpan={7} className="faint" style={{ padding: 16 }}>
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
                  {it.entity_type}{" "}
                  <span className="faint">{it.entity_id.slice(0, 8)}</span>
                </td>
                <td>{ACTION_LABEL[it.action] ?? it.action}</td>
                <td>{it.field ?? "—"}</td>
                <td className="faint">
                  {formatAuditValue(it.field, it.old_value, centre?.timezone)}
                </td>
                <td>
                  {formatAuditValue(it.field, it.new_value, centre?.timezone)}
                </td>
                <td>{it.actor_name || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
