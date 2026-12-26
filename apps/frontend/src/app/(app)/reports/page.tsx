"use client";

/**
 * Reports hub (Custom Reports redesign, direction 1a — Workbench).
 * Custom dashboards and saved queries are tabs above the built-in
 * operational reports. Tab + search live in the URL (`?tab=queries`).
 */
import * as React from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { createPortal } from "react-dom";
import { NavigationTile } from "@/components/ui/material-controls";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { ReportsConfirmDialog } from "@/components/reports/reports-confirm-dialog";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  useDashboards,
  useSavedQueries,
  useCreateDashboard,
  useDeleteSavedQuery,
  type SavedQuery,
} from "@/lib/reports-dashboard-api";
import { formatDateAU, relativeTime } from "@/lib/relative-time";
import { feedback } from "@/lib/feedback";

const OPERATIONAL_REPORTS = [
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

type HubTab = "dashboards" | "queries";

export default function ReportsHubPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { centre } = useCentre();
  const { isLoading: meLoading, can } = useCurrentUser();
  const canReadDashboards = can("reports.dashboard.read");
  const canWriteDashboards = can("reports.dashboard.write");
  const canWriteReports = can("reports.custom_report.write");
  const canDeleteReports = can("reports.custom_report.delete");
  const canReadReports = can("reports.custom_report.read") || canWriteReports;
  const canReadCustom = canReadDashboards || canReadReports;

  const wantsQueries = searchParams.get("tab") === "queries";
  const tab: HubTab =
    canReadReports && (wantsQueries || !canReadDashboards)
      ? "queries"
      : "dashboards";
  const [search, setSearch] = React.useState("");
  const [deleteTarget, setDeleteTarget] = React.useState<SavedQuery | null>(
    null,
  );
  const [creatingDashboard, setCreatingDashboard] = React.useState(false);
  const [newDashboardName, setNewDashboardName] = React.useState("");

  const { data: dashboards = [], isLoading: dashboardsLoading } =
    useDashboards(canReadDashboards);
  const { data: queries = [], isLoading: queriesLoading } =
    useSavedQueries(canReadReports);
  const createDashboard = useCreateDashboard();
  const deleteQuery = useDeleteSavedQuery();

  const hasAnyReport =
    canReadCustom || OPERATIONAL_REPORTS.some((r) => can(r.permission));

  function setTab(next: HubTab) {
    const params = new URLSearchParams(searchParams.toString());
    if (next === "dashboards") params.delete("tab");
    else params.set("tab", next);
    const qs = params.toString();
    router.replace(qs ? `/reports?${qs}` : "/reports", { scroll: false });
  }

  function handleCreateDashboard() {
    const name = newDashboardName.trim();
    if (!name) return;
    createDashboard.mutate(
      { name },
      {
        onSuccess: (d) => {
          setCreatingDashboard(false);
          setNewDashboardName("");
          router.push(`/reports/dashboards/${d.id}?edit=1`);
        },
        onError: () => feedback.error("Failed to create dashboard."),
      },
    );
  }

  function handleDeleteQuery() {
    if (!deleteTarget) return;
    deleteQuery.mutate(deleteTarget.id, {
      onSuccess: () => {
        feedback.success("Query deleted.");
        setDeleteTarget(null);
      },
      onError: () => feedback.error("Failed to delete query."),
    });
  }

  if (meLoading) {
    return <div className="page fade-in empty">Loading…</div>;
  }

  const q = search.trim().toLowerCase();
  const filteredDashboards = dashboards.filter(
    (d) =>
      !q ||
      d.name.toLowerCase().includes(q) ||
      d.card_names.some((n) => n.toLowerCase().includes(q)),
  );
  const filteredQueries = queries.filter(
    (item) =>
      !q ||
      item.name.toLowerCase().includes(q) ||
      (item.description ?? "").toLowerCase().includes(q),
  );

  const deleteBody = deleteTarget
    ? deleteTarget.used_on.length > 0
      ? `Its cards will also be removed from: ${deleteTarget.used_on
          .map((u) => u.dashboard_name)
          .join(", ")}. This can’t be undone.`
      : "It isn’t on any dashboard. This can’t be undone."
    : "";

  return (
    <div className="page fade-in field-sheet field-sheet-list rpt-hub">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} · Reports</div>
          <h1 className="title">Reports</h1>
          <p className="subtitle">
            Built-in centre reports, plus the dashboards and SQL queries your
            centre writes.
          </p>
        </div>
        {(canWriteDashboards || canWriteReports) && (
          <div className="rpt-actions">
            {canWriteDashboards && (
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => setCreatingDashboard(true)}
              >
                <Icon name="layout-dashboard" />
                New dashboard
              </button>
            )}
            {canWriteReports && (
              <Link href="/reports/queries/new" className="btn btn-primary">
                <Icon name="plus" />
                New query
              </Link>
            )}
          </div>
        )}
      </div>

      {!hasAnyReport ? (
        <div className="section-empty faint">
          No reports available for your permissions.
        </div>
      ) : (
        <>
          {canReadCustom && (
            <section aria-label="Custom reports">
              <div className="rpt-section-head">
                <h2>Custom reports</h2>
                <span>Written in SQL by your centre</span>
              </div>

              <div className="rpt-toolbar">
                <div className="seg" role="tablist" aria-label="Custom reports">
                  {canReadDashboards && (
                    <button
                      type="button"
                      role="tab"
                      aria-selected={tab === "dashboards"}
                      className={tab === "dashboards" ? "on" : undefined}
                      onClick={() => setTab("dashboards")}
                    >
                      Dashboards {dashboards.length}
                    </button>
                  )}
                  {canReadReports && (
                    <button
                      type="button"
                      role="tab"
                      aria-selected={tab === "queries"}
                      className={tab === "queries" ? "on" : undefined}
                      onClick={() => setTab("queries")}
                    >
                      Saved queries {queries.length}
                    </button>
                  )}
                </div>
                <label className="rpt-search">
                  <Icon name="search" />
                  <input
                    type="search"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder={
                      tab === "dashboards"
                        ? "Search dashboards…"
                        : "Search saved queries…"
                    }
                    aria-label={
                      tab === "dashboards"
                        ? "Search dashboards"
                        : "Search saved queries"
                    }
                  />
                </label>
              </div>

              <div className="rpt-register-wrap">
                {tab === "dashboards" ? (
                  <div
                    className="rpt-register"
                    role="table"
                    aria-label="Dashboards"
                  >
                    <div className="rpt-reg-head rpt-reg-dashboards" role="row">
                      <span>Dashboard</span>
                      <span className="rpt-num">Cards</span>
                      <span>Created</span>
                      <span>Created by</span>
                    </div>
                    {dashboardsLoading ? (
                      <div className="rpt-empty-cell">Loading…</div>
                    ) : filteredDashboards.length === 0 ? (
                      <div className="rpt-empty-cell">
                        {dashboards.length === 0
                          ? "No dashboards yet."
                          : `No dashboards match “${search.trim()}”.`}
                      </div>
                    ) : (
                      filteredDashboards.map((d) => (
                        <button
                          key={d.id}
                          type="button"
                          className="rpt-reg-row rpt-reg-dashboards"
                          onClick={() =>
                            router.push(`/reports/dashboards/${d.id}`)
                          }
                        >
                          <span className="rpt-reg-main">
                            <span className="rpt-reg-name">{d.name}</span>
                            {d.card_names.length > 0 && (
                              <span
                                className="rpt-ellipsis rpt-reg-sub"
                                style={{ display: "block" }}
                              >
                                {d.card_names.join(" · ")}
                              </span>
                            )}
                          </span>
                          <span className="rpt-num">{d.card_count}</span>
                          <span>{formatDateAU(d.created_at)}</span>
                          <span>{d.created_by_name ?? "—"}</span>
                        </button>
                      ))
                    )}
                  </div>
                ) : (
                  <div
                    className="rpt-register rpt-register-queries"
                    role="table"
                    aria-label="Saved queries"
                  >
                    <div className="rpt-reg-head rpt-reg-queries" role="row">
                      <span>Query</span>
                      <span>On dashboards</span>
                      <span>Last edited</span>
                      <span>Edited by</span>
                      <span />
                    </div>
                    {queriesLoading ? (
                      <div className="rpt-empty-cell">Loading…</div>
                    ) : filteredQueries.length === 0 ? (
                      <div className="rpt-empty-cell">
                        {queries.length === 0
                          ? "No saved queries yet."
                          : `No saved queries match “${search.trim()}”.`}
                      </div>
                    ) : (
                      filteredQueries.map((item) => (
                        <div
                          key={item.id}
                          className="rpt-reg-row rpt-reg-queries"
                        >
                          <span className="rpt-reg-main">
                            <button
                              type="button"
                              className="rpt-reg-name"
                              onClick={() =>
                                router.push(`/reports/queries/${item.id}/edit`)
                              }
                            >
                              {item.name}
                            </button>
                            {item.description && (
                              <span
                                className="rpt-ellipsis rpt-reg-sub"
                                style={{ display: "block" }}
                              >
                                {item.description}
                              </span>
                            )}
                          </span>
                          <span className="rpt-reg-main">
                            {item.used_on.length === 0 ? (
                              <span className="rpt-reg-sub">
                                Not on a dashboard
                              </span>
                            ) : (
                              item.used_on.map((u, i) => (
                                <React.Fragment key={u.dashboard_id}>
                                  {i > 0 && ", "}
                                  <button
                                    type="button"
                                    className="rpt-usage-link"
                                    onClick={() =>
                                      router.push(
                                        `/reports/dashboards/${u.dashboard_id}`,
                                      )
                                    }
                                  >
                                    {u.dashboard_name}
                                  </button>
                                </React.Fragment>
                              ))
                            )}
                          </span>
                          <span>{relativeTime(item.updated_at)}</span>
                          <span>
                            {item.updated_by_name ??
                              item.created_by_name ??
                              "—"}
                          </span>
                          <span className="rpt-row-actions">
                            {canWriteReports && (
                              <Link
                                href={`/reports/queries/${item.id}/edit`}
                                className="btn btn-ghost btn-sm"
                              >
                                <Icon
                                  name="edit"
                                  style={{ width: 13, height: 13 }}
                                />
                                Edit
                              </Link>
                            )}
                            {canDeleteReports && (
                              <button
                                type="button"
                                className="rpt-icon-btn rpt-danger"
                                aria-label={`Delete ${item.name}`}
                                title="Delete query"
                                onClick={() => setDeleteTarget(item)}
                              >
                                <Icon name="trash-2" />
                              </button>
                            )}
                          </span>
                        </div>
                      ))
                    )}
                  </div>
                )}
              </div>
            </section>
          )}

          <section aria-label="Operational reports">
            <div className="rpt-section-head">
              <h2>Operational reports</h2>
              <span>Built into SIMS</span>
            </div>
            <nav className="section-register" aria-label="Operational reports">
              {OPERATIONAL_REPORTS.map((r) => (
                <Can key={r.href} permission={r.permission}>
                  <NavigationTile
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
          </section>
        </>
      )}

      <ReportsConfirmDialog
        open={deleteTarget !== null}
        title={deleteTarget ? `Delete “${deleteTarget.name}”?` : ""}
        body={deleteBody}
        pending={deleteQuery.isPending}
        onConfirm={handleDeleteQuery}
        onCancel={() => setDeleteTarget(null)}
      />

      {creatingDashboard &&
        createPortal(
          <div
            className="rpt-modal-backdrop"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget) setCreatingDashboard(false);
            }}
          >
            <div
              className="rpt-modal rpt-confirm"
              role="dialog"
              aria-modal="true"
              aria-label="New dashboard"
            >
              <h2>New dashboard</h2>
              <div style={{ marginBottom: 18 }}>
                <label className="rpt-label" htmlFor="rpt-new-dashboard-name">
                  Dashboard name
                </label>
                <input
                  id="rpt-new-dashboard-name"
                  className="rpt-input"
                  value={newDashboardName}
                  onChange={(e) => setNewDashboardName(e.target.value)}
                  onKeyDown={(e) =>
                    e.key === "Enter" && handleCreateDashboard()
                  }
                  placeholder="e.g. Centre overview"
                  autoFocus
                  maxLength={255}
                />
              </div>
              <div className="rpt-modal-actions">
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => setCreatingDashboard(false)}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={handleCreateDashboard}
                  disabled={
                    createDashboard.isPending || !newDashboardName.trim()
                  }
                >
                  Create and open
                </button>
              </div>
            </div>
          </div>,
          document.body,
        )}
    </div>
  );
}
