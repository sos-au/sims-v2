"use client";

/**
 * Dashboard view (Custom Reports redesign 1a): horizontal tab bar, view /
 * edit modes, per-card results, add-card dialog, undo-able card removal.
 */

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { AddCardDialog } from "@/components/reports/add-card-dialog";
import {
  ChartTypeSeg,
  chartTypeIcon,
  chartTypeLabel,
} from "@/components/reports/chart-type-seg";
import { ReportChart } from "@/components/reports/report-chart";
import { ReportsConfirmDialog } from "@/components/reports/reports-confirm-dialog";
import { feedback } from "@/lib/feedback";
import { extractErrorDetail, plainQueryError } from "@/lib/query-errors";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { formatDateAU, relativeTime } from "@/lib/relative-time";
import {
  downloadCustomReportCsv,
  useAddCard,
  useDashboard,
  useDeleteDashboard,
  useRemoveCard,
  useRunSavedQuery,
  useUpdateCard,
  useUpdateDashboard,
  useUpdateTab,
  type ChartType,
  type DashboardCard,
  type DashboardTab,
  type QueryRunResult,
} from "@/lib/reports-dashboard-api";

// ---------------------------------------------------------------------------
// Card
// ---------------------------------------------------------------------------

function DashboardCardView({
  card,
  tab,
  editMode,
  canWrite,
  canEditQuery,
  canExport,
  refreshKey,
  refreshing,
  justAdded,
  onRefreshed,
}: {
  card: DashboardCard;
  tab: DashboardTab;
  editMode: boolean;
  canWrite: boolean;
  canEditQuery: boolean;
  canExport: boolean;
  refreshKey: number;
  refreshing: boolean;
  justAdded: boolean;
  onRefreshed: () => void;
}) {
  const dashboardId = card.dashboard_id;
  const updateCard = useUpdateCard(dashboardId);
  const removeCard = useRemoveCard(dashboardId);
  const addCard = useAddCard(dashboardId);
  const runMutation = useRunSavedQuery();

  const [result, setResult] = React.useState<QueryRunResult | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [refreshedAt, setRefreshedAt] = React.useState<Date | null>(null);
  const [exporting, setExporting] = React.useState(false);

  function handleExport() {
    setExporting(true);
    downloadCustomReportCsv(card.saved_query_id)
      .catch(() => feedback.error("Failed to export the report."))
      .finally(() => setExporting(false));
  }

  const onRefreshedRef = React.useRef(onRefreshed);
  React.useEffect(() => {
    onRefreshedRef.current = onRefreshed;
  }, [onRefreshed]);

  const mutateAsync = runMutation.mutateAsync;
  React.useEffect(() => {
    let cancelled = false;
    mutateAsync(card.saved_query_id)
      .then((data) => {
        if (cancelled) return;
        setResult(data);
        setError(null);
        setRefreshedAt(new Date());
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(plainQueryError(extractErrorDetail(err)));
      })
      .finally(() => {
        if (cancelled) return;
        setLoading(false);
        onRefreshedRef.current();
      });
    return () => {
      cancelled = true;
    };
  }, [card.saved_query_id, refreshKey, mutateAsync]);

  const siblings = tab.cards;
  const index = siblings.findIndex((c) => c.id === card.id);

  function moveInTab(nextIndex: number) {
    updateCard.mutate(
      { cardId: card.id, body: { position: nextIndex } },
      { onError: () => feedback.error("Failed to move card.") },
    );
  }

  function moveToTab(tabId: string) {
    updateCard.mutate(
      { cardId: card.id, body: { tab_id: tabId } },
      { onError: () => feedback.error("Failed to move card.") },
    );
  }

  function handleRemove() {
    const removed = card;
    const removedIndex = index;
    const removedTabId = tab.id;
    removeCard.mutate(card.id, {
      onSuccess: () => {
        feedback.success({
          title: "Card removed from dashboard.",
          duration: 4500,
          action: {
            label: "Undo",
            onClick: () => {
              addCard.mutate(
                {
                  saved_query_id: removed.saved_query_id,
                  chart_type: removed.chart_type,
                  chart_config: removed.chart_config ?? undefined,
                  tab_id: removedTabId,
                  position: removedIndex,
                },
                {
                  onError: () => {
                    // The tab was pruned when its last card was removed;
                    // recreate it under its old name instead.
                    addCard.mutate(
                      {
                        saved_query_id: removed.saved_query_id,
                        chart_type: removed.chart_type,
                        chart_config: removed.chart_config ?? undefined,
                        tab_name: tab.name,
                      },
                      {
                        onError: () =>
                          feedback.error("Failed to restore card."),
                      },
                    );
                  },
                },
              );
            },
          },
        });
      },
      onError: () => feedback.error("Failed to remove card."),
    });
  }

  const query = card.saved_query;

  return (
    <article className={`rpt-card${justAdded ? " rpt-just-added" : ""}`}>
      <div className="rpt-card-head">
        <div className="rpt-card-title">
          <h3>
            {query?.name ?? card.saved_query_id}
            {justAdded && <span className="rpt-badge-ok">Just added</span>}
          </h3>
          {query?.description && <p>{query.description}</p>}
        </div>
        {editMode && canWrite ? (
          <div className="rpt-card-tools">
            <ChartTypeSeg
              iconOnly
              value={card.chart_type}
              onChange={(type: ChartType) =>
                updateCard.mutate(
                  { cardId: card.id, body: { chart_type: type } },
                  {
                    onError: () =>
                      feedback.error("Failed to update chart type."),
                  },
                )
              }
              ariaLabel="Card chart type"
            />
            {siblings.length > 1 && (
              <>
                <button
                  type="button"
                  className="rpt-icon-btn rpt-bordered"
                  aria-label="Move earlier in this tab"
                  title="Move earlier in this tab"
                  disabled={index <= 0}
                  onClick={() => moveInTab(index - 1)}
                >
                  <Icon name="arrow-left" />
                </button>
                <button
                  type="button"
                  className="rpt-icon-btn rpt-bordered"
                  aria-label="Move later in this tab"
                  title="Move later in this tab"
                  disabled={index >= siblings.length - 1}
                  onClick={() => moveInTab(index + 1)}
                >
                  <Icon name="arrowRight" />
                </button>
              </>
            )}
            <select
              className="rpt-select"
              style={{ minHeight: 32, fontSize: 13 }}
              aria-label="Move to tab…"
              value=""
              onChange={(e) => {
                if (e.target.value) moveToTab(e.target.value);
              }}
            >
              <option value="" disabled>
                Move to tab…
              </option>
              {siblings.length > 1 && (
                <option value="new">Its own new tab</option>
              )}
              <MoveToTabOptions
                dashboardId={dashboardId}
                currentTabId={tab.id}
              />
            </select>
            <button
              type="button"
              className="rpt-icon-btn rpt-danger"
              aria-label="Remove card"
              title="Remove card"
              onClick={handleRemove}
            >
              <Icon name="x" />
            </button>
          </div>
        ) : (
          <div className="rpt-card-tools">
            <span className="rpt-card-type">
              <Icon name={chartTypeIcon(card.chart_type)} />
              {chartTypeLabel(card.chart_type)}
              {result ? ` · ${result.row_count} rows` : ""}
            </span>
            {canExport && (
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                disabled={exporting}
                onClick={handleExport}
              >
                {exporting ? "Exporting…" : "Export"}
              </button>
            )}
            {canEditQuery && (
              <Link
                href={`/reports/queries/${card.saved_query_id}/edit`}
                className="btn btn-ghost btn-sm"
              >
                Edit query
              </Link>
            )}
          </div>
        )}
      </div>

      <div className="rpt-card-body">
        {loading || refreshing ? (
          <div className="rpt-result-idle">Refreshing…</div>
        ) : error ? (
          <div className="rpt-error-box" role="alert">
            <Icon name="alert-triangle" />
            <div>
              <strong>The query didn’t run</strong>
              <div>{error}</div>
            </div>
          </div>
        ) : result ? (
          <ReportChart
            result={result}
            chartType={card.chart_type}
            maxRows={50}
          />
        ) : null}
      </div>

      <div className="rpt-card-foot">
        Query by {query?.created_by_name ?? query?.updated_by_name ?? "—"} ·
        Refreshed {refreshedAt ? relativeTime(refreshedAt.toISOString()) : "…"}
      </div>
    </article>
  );
}

/** The other tabs of this dashboard as <option>s (kept tiny for the select). */
function MoveToTabOptions({
  dashboardId,
  currentTabId,
}: {
  dashboardId: string;
  currentTabId: string;
}) {
  const { data: dashboard } = useDashboard(dashboardId);
  if (!dashboard) return null;
  return (
    <>
      {dashboard.tabs
        .filter((t) => t.id !== currentTabId)
        .map((t) => (
          <option key={t.id} value={t.id}>
            {t.name}
          </option>
        ))}
    </>
  );
}

// ---------------------------------------------------------------------------
// Dashboard view
// ---------------------------------------------------------------------------

export function DashboardView({
  dashboardId,
  startInEditMode = false,
}: {
  dashboardId: string;
  startInEditMode?: boolean;
}) {
  const router = useRouter();
  const { centre } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("reports.dashboard.read");
  const canWrite = can("reports.dashboard.write");
  const canDelete = can("reports.dashboard.delete");
  const canEditQuery = can("reports.custom_report.write");
  const canExport = can("reports.custom_report.export");

  const { data: dashboard, isLoading } = useDashboard(dashboardId);
  const updateDashboard = useUpdateDashboard(dashboardId);
  const deleteDashboard = useDeleteDashboard();
  const updateTab = useUpdateTab(dashboardId);

  const [editMode, setEditMode] = React.useState(startInEditMode);
  const [activeTabId, setActiveTabId] = React.useState<string | null>(null);
  const [refreshKey, setRefreshKey] = React.useState(0);
  const [refreshing, setRefreshing] = React.useState(false);
  const pendingRefreshesRef = React.useRef(0);
  const [lastRefreshedAt, setLastRefreshedAt] = React.useState<Date | null>(
    null,
  );
  const [justAddedCardId, setJustAddedCardId] = React.useState<string | null>(
    null,
  );
  const [addOpen, setAddOpen] = React.useState(false);
  const [deleteOpen, setDeleteOpen] = React.useState(false);
  const [nameDraft, setNameDraft] = React.useState<string | null>(null);
  const [descDraft, setDescDraft] = React.useState<string | null>(null);
  const [tabNameDraft, setTabNameDraft] = React.useState<{
    tabId: string;
    name: string;
  } | null>(null);

  const tabs = React.useMemo(() => dashboard?.tabs ?? [], [dashboard]);
  const activeTab = tabs.find((t) => t.id === activeTabId) ?? tabs[0] ?? null;
  const totalCards = tabs.reduce((n, t) => n + t.cards.length, 0);

  function handleRefresh() {
    if (!dashboard) return;
    // Only the active tab's cards are mounted, so only they re-run.
    const mounted = activeTab?.cards.length ?? 0;
    if (mounted === 0) {
      setLastRefreshedAt(new Date());
      return;
    }
    pendingRefreshesRef.current = mounted;
    setRefreshing(true);
    setRefreshKey((k) => k + 1);
  }

  function enterEdit() {
    if (!dashboard) return;
    setNameDraft(dashboard.name);
    setDescDraft(dashboard.description ?? "");
    setEditMode(true);
  }

  function exitEdit() {
    if (
      dashboard &&
      nameDraft !== null &&
      (nameDraft.trim() !== dashboard.name ||
        (descDraft ?? "") !== (dashboard.description ?? ""))
    ) {
      if (!nameDraft.trim()) {
        feedback.error("Give the dashboard a name.");
        return;
      }
      updateDashboard.mutate(
        { name: nameDraft.trim(), description: descDraft?.trim() || undefined },
        { onError: () => feedback.error("Failed to save dashboard.") },
      );
    }
    setEditMode(false);
    setJustAddedCardId(null);
    setTabNameDraft(null);
  }

  function saveTabName(tab: DashboardTab) {
    if (!tabNameDraft || tabNameDraft.tabId !== tab.id) return;
    const name = tabNameDraft.name.trim();
    if (name && name !== tab.name) {
      updateTab.mutate(
        { tabId: tab.id, body: { name } },
        { onError: () => feedback.error("Failed to rename tab.") },
      );
    }
    setTabNameDraft(null);
  }

  function moveTab(tab: DashboardTab, delta: number) {
    const idx = tabs.findIndex((t) => t.id === tab.id);
    const next = idx + delta;
    if (next < 0 || next >= tabs.length) return;
    updateTab.mutate(
      { tabId: tab.id, body: { position: next } },
      { onError: () => feedback.error("Failed to move tab.") },
    );
  }

  function handleDeleteDashboard() {
    deleteDashboard.mutate(dashboardId, {
      onSuccess: () => {
        feedback.success("Dashboard deleted.");
        router.push("/reports?tab=dashboards");
      },
      onError: () => feedback.error("Failed to delete dashboard."),
    });
  }

  function onCardRefreshed() {
    if (pendingRefreshesRef.current <= 0) return;
    pendingRefreshesRef.current -= 1;
    if (pendingRefreshesRef.current === 0) {
      setRefreshing(false);
      setLastRefreshedAt(new Date());
    }
  }

  function onTabKeyDown(e: React.KeyboardEvent, index: number) {
    let next: number | null = null;
    if (e.key === "ArrowRight") next = (index + 1) % tabs.length;
    else if (e.key === "ArrowLeft")
      next = (index - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = tabs.length - 1;
    if (next === null) return;
    e.preventDefault();
    const tab = tabs[next];
    if (tab) {
      setActiveTabId(tab.id);
      document.getElementById(`rpt-tab-${tab.id}`)?.focus();
    }
  }

  if (meLoading || isLoading)
    return <div className="page fade-in empty">Loading…</div>;
  if (!canRead)
    return <div className="page fade-in empty">Permission denied.</div>;
  if (!dashboard)
    return <div className="page fade-in empty">Dashboard not found.</div>;

  const justAddedTabId = justAddedCardId
    ? tabs.find((t) => t.cards.some((c) => c.id === justAddedCardId))?.id
    : null;

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <Link href="/reports?tab=dashboards" className="rpt-backlink">
        <Icon name="chevLeft" />
        Reports · Dashboards
      </Link>

      <div className="page-head">
        <div>
          <div className="eyebrow">
            {centre?.name ?? "…"} · Reports · Dashboards
          </div>
          {editMode ? (
            <input
              className="rpt-input"
              style={{
                fontSize: "clamp(1.6rem, 2.6vw, 2.2rem)",
                fontWeight: 600,
                letterSpacing: "-0.03em",
                minHeight: 52,
                maxWidth: 640,
              }}
              value={nameDraft ?? dashboard.name}
              onChange={(e) => setNameDraft(e.target.value)}
              aria-label="Dashboard name"
              maxLength={255}
            />
          ) : (
            <h1 className="title">{dashboard.name}</h1>
          )}
          {editMode ? (
            <input
              className="rpt-input"
              style={{ marginTop: 8, maxWidth: 640 }}
              value={descDraft ?? ""}
              onChange={(e) => setDescDraft(e.target.value)}
              placeholder="What is this dashboard for?"
              aria-label="Dashboard description"
            />
          ) : (
            dashboard.description && (
              <p className="subtitle">{dashboard.description}</p>
            )
          )}
        </div>
        <div className="rpt-actions">
          {editMode ? (
            <>
              {canDelete && (
                <button
                  type="button"
                  className="rpt-danger-text"
                  onClick={() => setDeleteOpen(true)}
                >
                  Delete dashboard
                </button>
              )}
              {canWrite && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => setAddOpen(true)}
                >
                  <Icon name="plus" />
                  Add card
                </button>
              )}
              <button
                type="button"
                className="btn btn-primary"
                onClick={exitEdit}
              >
                <Icon name="check" />
                Done
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={handleRefresh}
                disabled={refreshing}
              >
                <Icon name="refresh-cw" />
                {refreshing ? "Refreshing…" : "Refresh"}
              </button>
              {canWrite && (
                <>
                  <button
                    type="button"
                    className="btn btn-ghost"
                    onClick={enterEdit}
                  >
                    <Icon name="edit" />
                    Edit dashboard
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => setAddOpen(true)}
                  >
                    <Icon name="plus" />
                    Add card
                  </button>
                </>
              )}
            </>
          )}
        </div>
      </div>

      <p className="rpt-meta" style={{ margin: "0 0 14px" }}>
        {tabs.length} tab{tabs.length === 1 ? "" : "s"} · {totalCards} card
        {totalCards === 1 ? "" : "s"} · refreshed{" "}
        {lastRefreshedAt ? relativeTime(lastRefreshedAt.toISOString()) : "…"} ·
        created by {dashboard.created_by_name ?? "—"} on{" "}
        {formatDateAU(dashboard.created_at)}
      </p>

      {tabs.length === 0 ? (
        <div className="rpt-empty-dashboard">
          <h2>No cards on this dashboard yet</h2>
          <p>
            Each card shows one saved query as a table or a chart. Pick a query
            to start.
          </p>
          {canWrite && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => setAddOpen(true)}
            >
              <Icon name="plus" />
              Add card
            </button>
          )}
        </div>
      ) : (
        <>
          <div
            className="rpt-tabbar"
            role="tablist"
            aria-label="Dashboard tabs"
          >
            {tabs.map((tab, i) => {
              const isActive = activeTab?.id === tab.id;
              const icon =
                tab.cards.length > 1
                  ? "layout-grid"
                  : chartTypeIcon(tab.cards[0]?.chart_type ?? "table");
              return (
                <button
                  key={tab.id}
                  id={`rpt-tab-${tab.id}`}
                  type="button"
                  role="tab"
                  aria-selected={isActive}
                  aria-controls={`rpt-tabpanel-${tab.id}`}
                  tabIndex={isActive ? 0 : -1}
                  className="rpt-tab"
                  onClick={() => setActiveTabId(tab.id)}
                  onKeyDown={(e) => onTabKeyDown(e, i)}
                >
                  <Icon name={icon} />
                  {tab.name}
                  {tab.cards.length > 1 && (
                    <span className="rpt-tab-count">{tab.cards.length}</span>
                  )}
                  {justAddedTabId === tab.id && (
                    <span className="rpt-tab-newdot" aria-label="New card" />
                  )}
                </button>
              );
            })}
            {canWrite && (
              <button
                type="button"
                className="rpt-icon-btn"
                aria-label="Add card"
                title="Add card"
                style={{ alignSelf: "center", marginLeft: 4 }}
                onClick={() => setAddOpen(true)}
              >
                <Icon name="plus" />
              </button>
            )}
          </div>

          {editMode && activeTab && (
            <div className="rpt-tab-actions">
              <label
                className="rpt-label"
                htmlFor="rpt-tab-name"
                style={{ margin: 0 }}
              >
                Tab name
              </label>
              <input
                id="rpt-tab-name"
                className="rpt-input"
                value={
                  tabNameDraft?.tabId === activeTab.id
                    ? tabNameDraft.name
                    : activeTab.name
                }
                onChange={(e) =>
                  setTabNameDraft({ tabId: activeTab.id, name: e.target.value })
                }
                onBlur={() => saveTabName(activeTab)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") (e.target as HTMLInputElement).blur();
                }}
                maxLength={120}
              />
              <button
                type="button"
                className="rpt-icon-btn rpt-bordered"
                aria-label="Move tab left"
                title="Move tab left"
                disabled={tabs.findIndex((t) => t.id === activeTab.id) <= 0}
                onClick={() => moveTab(activeTab, -1)}
              >
                <Icon name="arrow-left" />
              </button>
              <button
                type="button"
                className="rpt-icon-btn rpt-bordered"
                aria-label="Move tab right"
                title="Move tab right"
                disabled={
                  tabs.findIndex((t) => t.id === activeTab.id) >=
                  tabs.length - 1
                }
                onClick={() => moveTab(activeTab, 1)}
              >
                <Icon name="arrowRight" />
              </button>
              <span className="rpt-meta">
                Cards on the same tab sit side by side.
              </span>
            </div>
          )}

          {activeTab && (
            <div
              role="tabpanel"
              id={`rpt-tabpanel-${activeTab.id}`}
              aria-labelledby={`rpt-tab-${activeTab.id}`}
              className="rpt-cards"
            >
              {activeTab.cards.map((card) => (
                <DashboardCardView
                  key={card.id}
                  card={card}
                  tab={activeTab}
                  editMode={editMode}
                  canWrite={canWrite}
                  canEditQuery={canEditQuery}
                  canExport={canExport}
                  refreshKey={refreshKey}
                  refreshing={refreshing}
                  justAdded={justAddedCardId === card.id}
                  onRefreshed={onCardRefreshed}
                />
              ))}
            </div>
          )}
        </>
      )}

      {addOpen && (
        <AddCardDialog
          dashboard={dashboard}
          onClose={() => setAddOpen(false)}
          onAdded={(card) => {
            setActiveTabId(card.tab_id);
            setJustAddedCardId(card.id);
          }}
        />
      )}

      <ReportsConfirmDialog
        open={deleteOpen}
        title={`Delete “${dashboard.name}”?`}
        body={`The ${totalCards} card${totalCards === 1 ? "" : "s"} on it will be removed. The saved queries stay. This can’t be undone.`}
        pending={deleteDashboard.isPending}
        onConfirm={handleDeleteDashboard}
        onCancel={() => setDeleteOpen(false)}
      />
    </div>
  );
}
