"use client";

/**
 * Settings → Roles & permissions.
 *
 * Minimal admin surface (table + modal) for assigning and revoking roles per
 * user, scoped to a centre with an optional expiry. Gated by the `role.assign`
 * permission both here (client) and on every endpoint (server). National roles
 * ignore the centre picker; centre-scoped roles require one.
 */
import * as React from "react";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  ASSIGNABLE_ROLES,
  roleLabel,
  useAssignRole,
  useRevokeRole,
  useUserRoles,
  useUsers,
  type UserRef,
} from "@/lib/roles-api";
import {
  formatDisplayDate,
  getTodayIsoDate,
  toUtcNaiveDateTime,
} from "@/lib/utils";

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

export default function RolesPage() {
  const { can, isLoading: meLoading } = useCurrentUser();
  const { data: users, isLoading } = useUsers();
  const [selected, setSelected] = React.useState<UserRef | null>(null);

  if (meLoading) return null;

  if (!can("role.assign")) {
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
          You need the <code>role.assign</code> permission to manage roles.
        </p>
      </div>
    );
  }

  return (
    <div className="page field-sheet field-sheet-list">
      <div className="page-head" style={{ marginBottom: 18 }}>
        <div>
          <div className="eyebrow">Settings</div>
          <h1 className="title">Roles &amp; permissions</h1>
          <p className="subtitle">
            Assign each user a role, scoped to a centre. Roles control what
            people can see and do.
          </p>
        </div>
      </div>

      <div className="card" style={{ overflow: "hidden" }}>
        <table className="tbl">
          <thead>
            <tr>
              <th>User</th>
              <th style={{ textAlign: "right" }}>Roles</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={2} className="faint" style={{ padding: 16 }}>
                  Loading users…
                </td>
              </tr>
            )}
            {users?.map((u) => (
              <tr
                key={u.id}
                style={{ cursor: "pointer" }}
                onClick={() => setSelected(u)}
              >
                <td style={{ fontWeight: 600 }}>{u.name}</td>
                <td style={{ textAlign: "right" }}>
                  <button
                    className="btn btn-ghost"
                    onClick={(e) => {
                      e.stopPropagation();
                      setSelected(u);
                    }}
                  >
                    Manage roles
                  </button>
                </td>
              </tr>
            ))}
            {users && users.length === 0 && !isLoading && (
              <tr>
                <td colSpan={2} className="faint" style={{ padding: 16 }}>
                  No users yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {selected && (
        <ManageRolesModal user={selected} onClose={() => setSelected(null)} />
      )}
    </div>
  );
}

function ManageRolesModal({
  user,
  onClose,
}: {
  user: UserRef;
  onClose: () => void;
}) {
  const { centres } = useCentre();
  const { data: assignments, isLoading } = useUserRoles(user.id);
  const assign = useAssignRole(user.id);
  const revoke = useRevokeRole(user.id);

  const [roleName, setRoleName] = React.useState<string>("");
  const [centreId, setCentreId] = React.useState<string>("");
  const [expiresAt, setExpiresAt] = React.useState<string>("");

  const selectedRole = ASSIGNABLE_ROLES.find((r) => r.name === roleName);
  const selectedCentre = centres.find((c) => c.id === centreId);
  const needsCentre = selectedRole ? !selectedRole.national : false;
  const canSubmit =
    !!roleName && (!needsCentre || !!centreId) && !assign.isPending;
  const minimumExpiry = getTodayIsoDate(
    needsCentre ? selectedCentre?.timezone : "UTC",
  );

  const submit = () => {
    if (!canSubmit) return;
    if (expiresAt && expiresAt < minimumExpiry) {
      toast.error("Expiry date cannot be in the past");
      return;
    }
    assign.mutate(
      {
        role_name: roleName,
        grant_source: "ADMIN",
        centre_id: needsCentre ? centreId : null,
        expires_at: expiresAt
          ? toUtcNaiveDateTime(
              expiresAt,
              needsCentre ? selectedCentre?.timezone : "UTC",
            )
          : null,
      },
      {
        onSuccess: () => {
          toast.success(`Assigned ${roleLabel(roleName)}`);
          setRoleName("");
          setCentreId("");
          setExpiresAt("");
        },
        onError: (err) =>
          toast.error(
            err instanceof Error && err.name !== "AbortError"
              ? err.message
              : "Could not assign role",
          ),
      },
    );
  };

  return (
    <div
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 50,
        background: "oklch(0.2 0.03 262 / 0.45)",
        display: "grid",
        placeItems: "center",
        padding: 20,
      }}
      onClick={onClose}
    >
      <div
        className="card"
        style={{
          width: "min(560px, 100%)",
          maxHeight: "88vh",
          overflowY: "auto",
          background: "var(--surface)",
        }}
        onClick={(e) => e.stopPropagation()}
      >
        <div
          className="row"
          style={{
            justifyContent: "space-between",
            padding: "16px 20px",
            borderBottom: "1px solid var(--line)",
          }}
        >
          <div>
            <div className="faint" style={{ fontSize: 12, fontWeight: 700 }}>
              MANAGE ROLES
            </div>
            <div style={{ fontWeight: 800, fontSize: 16 }}>{user.name}</div>
          </div>
          <button className="icon-btn" onClick={onClose} aria-label="Close">
            <Icon name="x" />
          </button>
        </div>

        {/* current assignments */}
        <div style={{ padding: "16px 20px" }}>
          <div
            className="faint"
            style={{ fontSize: 12, fontWeight: 700, marginBottom: 8 }}
          >
            CURRENT ROLES
          </div>
          {isLoading && <div className="faint">Loading…</div>}
          {assignments && assignments.length === 0 && (
            <div className="faint" style={{ fontSize: 13 }}>
              No roles assigned — this user sees nothing.
            </div>
          )}
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {assignments?.map((a) => (
              <div
                key={a.id}
                className="row"
                style={{
                  justifyContent: "space-between",
                  padding: "10px 12px",
                  border: "1px solid var(--line)",
                  borderRadius: 10,
                }}
              >
                <div>
                  <div style={{ fontWeight: 700, fontSize: 13.5 }}>
                    {roleLabel(a.role_name)}
                  </div>
                  <div className="faint" style={{ fontSize: 12 }}>
                    {a.is_national
                      ? "National (all centres)"
                      : (a.centre_name ?? a.centre_id ?? "No centre scope")}
                    {a.expires_at
                      ? ` · expires ${
                          formatDisplayDate(
                            a.expires_at,
                            centres.find((c) => c.id === a.centre_id)
                              ?.timezone ?? (a.is_national ? "UTC" : undefined),
                          ) ?? "—"
                        }`
                      : ""}
                  </div>
                </div>
                <button
                  className="btn btn-ghost"
                  disabled={revoke.isPending}
                  onClick={() =>
                    revoke.mutate(a.id, {
                      onSuccess: () => toast.success("Role revoked"),
                      onError: (err) =>
                        toast.error(
                          err instanceof Error && err.name !== "AbortError"
                            ? err.message
                            : "Could not revoke",
                        ),
                    })
                  }
                >
                  <Icon name="x" /> Revoke
                </button>
              </div>
            ))}
          </div>
        </div>

        {/* assign form */}
        <div
          style={{
            padding: "4px 20px 20px",
            borderTop: "1px solid var(--line)",
          }}
        >
          <div
            className="faint"
            style={{ fontSize: 12, fontWeight: 700, margin: "14px 0 10px" }}
          >
            ASSIGN A ROLE
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              <span className="faint" style={{ fontSize: 12 }}>
                Role
              </span>
              <select
                style={inputStyle}
                value={roleName}
                onChange={(e) => setRoleName(e.target.value)}
              >
                <option value="">Select a role…</option>
                {ASSIGNABLE_ROLES.map((r) => (
                  <option key={r.name} value={r.name}>
                    {r.label}
                  </option>
                ))}
              </select>
            </label>

            {needsCentre && (
              <label
                style={{ display: "flex", flexDirection: "column", gap: 4 }}
              >
                <span className="faint" style={{ fontSize: 12 }}>
                  Centre
                </span>
                <select
                  style={inputStyle}
                  value={centreId}
                  onChange={(e) => setCentreId(e.target.value)}
                >
                  <option value="">Select a centre…</option>
                  {centres.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </label>
            )}

            <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              <span className="faint" style={{ fontSize: 12 }}>
                Expires (optional)
              </span>
              <input
                style={inputStyle}
                type="date"
                value={expiresAt}
                min={getTodayIsoDate(
                  needsCentre ? selectedCentre?.timezone : "UTC",
                )}
                onChange={(e) => setExpiresAt(e.target.value)}
              />
            </label>

            <button
              className="btn btn-primary"
              disabled={!canSubmit}
              onClick={submit}
            >
              <Icon name="plus" />{" "}
              {assign.isPending ? "Assigning…" : "Assign role"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
