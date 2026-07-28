"use client";

/**
 * Settings → Activity log.
 *
 * Read-only history of changes across entities (sevadars, rotation proposals,
 * waitlist entries, user roles, QR code regenerate/revert) — filterable by
 * entity type and centre. Gated by the `audit.read` permission.
 */
import * as React from "react";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { useAuditLog } from "@/lib/audit-log-api";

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
  { value: "user", label: "Users & roles" },
];

const ACTION_LABEL: Record<string, string> = {
  update: "Updated",
  grant: "Role granted",
  revoke: "Role revoked",
  "qr_code.regenerate": "QR regenerated",
  "qr_code.revert": "QR reverted",
};

function formatDateTime(iso: string): string {
  const d = new Date(iso);
  return d.toLocaleString(undefined, {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function ActivityLogPage() {
  const { can, isLoading: meLoading } = useCurrentUser();
  const { centreId } = useCentre();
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
                <td className="faint">{formatDateTime(it.created_at)}</td>
                <td>
                  {it.entity_type}{" "}
                  <span className="faint">{it.entity_id.slice(0, 8)}</span>
                </td>
                <td>{ACTION_LABEL[it.action] ?? it.action}</td>
                <td>{it.field ?? "—"}</td>
                <td className="faint">{it.old_value ?? "—"}</td>
                <td>{it.new_value ?? "—"}</td>
                <td>{it.actor_name || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
