"use client";

/**
 * Reports hub — catalogue of Spec 10 report surfaces.
 * Allocation demand planning is /allocation; this hub lists reports only.
 */
import Link from "next/link";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

export default function ReportsHubPage() {
  const { isLoading, can } = useCurrentUser();
  const hasAnyReport =
    can("reports.allocation.read") ||
    can("reports.compliance.read") ||
    can("reports.attendance.read") ||
    can("reports.seva.read");

  if (isLoading) {
    return <div style={{ padding: 24, color: "var(--muted)" }}>Loading…</div>;
  }

  return (
    <div style={{ padding: "20px 24px 48px", maxWidth: 720 }}>
      <h1 style={{ fontSize: 22, margin: 0 }}>Reports</h1>
      <p style={{ margin: "6px 0 20px", color: "var(--muted)", fontSize: 13 }}>
        Centre-scoped operational reports and exports.
      </p>

      {!hasAnyReport ? (
        <p style={{ color: "var(--muted)", fontSize: 13 }}>
          No reports available for your permissions.
        </p>
      ) : (
        <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
          <Can permission="reports.attendance.read">
            <li>
              <Link
                href="/reports/attendance"
                style={{
                  display: "flex",
                  alignItems: "flex-start",
                  gap: 12,
                  padding: "14px 0",
                  borderBottom: "1px solid var(--line)",
                  textDecoration: "none",
                  color: "inherit",
                }}
              >
                <Icon
                  name="reports"
                  style={{ width: 18, height: 18, marginTop: 2 }}
                />
                <span>
                  <span
                    style={{ display: "block", fontWeight: 600, fontSize: 14 }}
                  >
                    Sevadar attendance report
                  </span>
                  <span
                    style={{
                      display: "block",
                      marginTop: 4,
                      color: "var(--muted)",
                      fontSize: 13,
                    }}
                  >
                    Distinct attendance days with contact, status, card ID and
                    seva area columns, plus CSV export.
                  </span>
                </span>
              </Link>
            </li>
          </Can>
          <Can permission="reports.seva.read">
            <li>
              <Link
                href="/reports/seva"
                style={{
                  display: "flex",
                  alignItems: "flex-start",
                  gap: 12,
                  padding: "14px 0",
                  borderBottom: "1px solid var(--line)",
                  textDecoration: "none",
                  color: "inherit",
                }}
              >
                <Icon
                  name="reports"
                  style={{ width: 18, height: 18, marginTop: 2 }}
                />
                <span>
                  <span
                    style={{ display: "block", fontWeight: 600, fontSize: 14 }}
                  >
                    Seva report
                  </span>
                  <span
                    style={{
                      display: "block",
                      marginTop: 4,
                      color: "var(--muted)",
                      fontSize: 13,
                    }}
                  >
                    Active assignments with category, area, team, role and
                    dynamic certificate columns.
                  </span>
                </span>
              </Link>
            </li>
          </Can>
          <Can permission="reports.allocation.read">
            <li>
              <Link
                href="/reports/allocation"
                style={{
                  display: "flex",
                  alignItems: "flex-start",
                  gap: 12,
                  padding: "14px 0",
                  borderBottom: "1px solid var(--line)",
                  textDecoration: "none",
                  color: "inherit",
                }}
              >
                <Icon
                  name="reports"
                  style={{ width: 18, height: 18, marginTop: 2 }}
                />
                <span>
                  <span
                    style={{ display: "block", fontWeight: 600, fontSize: 14 }}
                  >
                    Allocation report
                  </span>
                  <span
                    style={{
                      display: "block",
                      marginTop: 4,
                      color: "var(--muted)",
                      fontSize: 13,
                    }}
                  >
                    Planned demand versus distinct active assignments, with CSV
                    export and TOTAL summary.
                  </span>
                </span>
              </Link>
            </li>
          </Can>
          <Can permission="reports.compliance.read">
            <li>
              <Link
                href="/reports/compliance"
                style={{
                  display: "flex",
                  alignItems: "flex-start",
                  gap: 12,
                  padding: "14px 0",
                  borderBottom: "1px solid var(--line)",
                  textDecoration: "none",
                  color: "inherit",
                }}
              >
                <Icon
                  name="reports"
                  style={{ width: 18, height: 18, marginTop: 2 }}
                />
                <span>
                  <span
                    style={{ display: "block", fontWeight: 600, fontSize: 14 }}
                  >
                    Induction &amp; certificate compliance
                  </span>
                  <span
                    style={{
                      display: "block",
                      marginTop: 4,
                      color: "var(--muted)",
                      fontSize: 13,
                    }}
                  >
                    Induction completion dates and certificate expiry (expired,
                    expiring, missing) for any centre certificate type.
                  </span>
                </span>
              </Link>
            </li>
          </Can>
        </ul>
      )}
    </div>
  );
}
