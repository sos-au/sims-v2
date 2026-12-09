"use client";

/**
 * Reports hub — catalogue of Spec 10 report surfaces.
 * Allocation demand planning is /allocation; this hub lists reports only.
 */
import { NavigationTile } from "@/components/ui/material-controls";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

const REPORTS = [
  {
    href: "/reports/attendance",
    permission: "reports.attendance.read",
    icon: "attendance",
    name: "Sevadar Attendance Report",
    desc: "Distinct attendance days with contact, status, card ID and seva area columns, plus CSV export.",
  },
  {
    href: "/reports/seva",
    permission: "reports.seva.read",
    icon: "assign",
    name: "Seva Report",
    desc: "Active assignments with category, area, team, role and dynamic certificate columns.",
  },
  {
    href: "/reports/allocation",
    permission: "reports.allocation.read",
    icon: "demand",
    name: "Allocation Report",
    desc: "Planned demand versus distinct active assignments, with CSV export and TOTAL summary.",
  },
  {
    href: "/reports/induction",
    permission: "reports.induction.read",
    icon: "check",
    name: "Induction Compliance Report",
    desc: "Which active sevadars have completed induction, with completion dates.",
  },
  {
    href: "/reports/certificates",
    permission: "reports.certificate.read",
    icon: "id",
    name: "Certificate Compliance Report",
    desc: "Certificate expiry (expired, expiring, missing) for any centre certificate type.",
  },
] as const;

export default function ReportsHubPage() {
  const { centre } = useCentre();
  const { isLoading, can } = useCurrentUser();
  const hasAnyReport = REPORTS.some((r) => can(r.permission));

  if (isLoading) {
    return <div className="page fade-in empty">Loading…</div>;
  }

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} · Reports</div>
          <h1 className="title">Reports</h1>
          <p className="subtitle">
            Centre-scoped operational reports and exports.
          </p>
        </div>
      </div>

      {!hasAnyReport ? (
        <div className="section-empty faint">
          No reports available for your permissions.
        </div>
      ) : (
        <nav className="section-register" aria-label="Reports">
          {REPORTS.map((r) => (
            <Can key={r.href} permission={r.permission}>
              <NavigationTile
                key={r.href}
                href={r.href}
                className="section-register-row"
              >
                <span className="section-register-icon" aria-hidden="true">
                  <Icon name={r.icon} style={{ width: 20, height: 20 }} />
                </span>
                <span className="section-register-copy">
                  <strong>{r.name}</strong>
                  <span>{r.desc}</span>
                </span>
                <Icon name="chevRight" className="section-register-arrow" />
              </NavigationTile>
            </Can>
          ))}
        </nav>
      )}
    </div>
  );
}
