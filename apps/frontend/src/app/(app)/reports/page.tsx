"use client";

/**
 * Reports hub — catalogue of Spec 10 report surfaces.
 * Allocation demand planning is /allocation; this hub lists reports only.
 */
import Link from "next/link";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

const REPORTS = [
  {
    href: "/reports/attendance",
    permission: "reports.attendance.read",
    name: "Sevadar attendance report",
    desc: "Distinct attendance days with contact, status, card ID and seva area columns, plus CSV export.",
  },
  {
    href: "/reports/seva",
    permission: "reports.seva.read",
    name: "Seva report",
    desc: "Active assignments with category, area, team, role and dynamic certificate columns.",
  },
  {
    href: "/reports/allocation",
    permission: "reports.allocation.read",
    name: "Allocation report",
    desc: "Planned demand versus distinct active assignments, with CSV export and TOTAL summary.",
  },
  {
    href: "/reports/induction",
    permission: "reports.induction.read",
    name: "Induction compliance report",
    desc: "Which active sevadars have completed induction, with completion dates.",
  },
  {
    href: "/reports/certificates",
    permission: "reports.certificate.read",
    name: "Certificate compliance report",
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
        <div className="empty card card-pad">
          No reports available for your permissions.
        </div>
      ) : (
        <div className="col" style={{ gap: 10 }}>
          {REPORTS.map((r) => (
            <Can key={r.href} permission={r.permission}>
              <Link
                href={r.href}
                className="card card-pad"
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 14,
                  textDecoration: "none",
                  color: "inherit",
                }}
              >
                <div
                  style={{
                    width: 36,
                    height: 36,
                    flexShrink: 0,
                    borderRadius: 9,
                    display: "grid",
                    placeItems: "center",
                    background: "var(--indigo-tint)",
                    color: "var(--indigo-700)",
                  }}
                >
                  <Icon name="reports" style={{ width: 17, height: 17 }} />
                </div>
                <div style={{ flex: 1 }}>
                  <div
                    style={{
                      fontWeight: 700,
                      fontSize: 13.5,
                      color: "var(--ink)",
                    }}
                  >
                    {r.name}
                  </div>
                  <div
                    className="faint"
                    style={{ fontSize: 12.5, marginTop: 2 }}
                  >
                    {r.desc}
                  </div>
                </div>
                <Icon
                  name="chevRight"
                  style={{ width: 17, height: 17, color: "var(--ink-faint)" }}
                />
              </Link>
            </Can>
          ))}
        </div>
      )}
    </div>
  );
}
