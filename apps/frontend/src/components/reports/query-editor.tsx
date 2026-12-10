"use client";

/**
 * Query editor (Custom Reports redesign 1a) — one component for new + edit.
 * SQL panel and results on the left; Details / On dashboards / Tables
 * inspector on the right. Editing a query runs it automatically on open.
 */

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import {
  ChartTypeSeg,
  chartTypeIcon,
  chartTypeLabel,
} from "@/components/reports/chart-type-seg";
import { ReportChart } from "@/components/reports/report-chart";
import { ReportsConfirmDialog } from "@/components/reports/reports-confirm-dialog";
import { SqlEditor } from "@/components/reports/sql-editor";
import { feedback } from "@/lib/feedback";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { queryKeys } from "@/lib/query-keys";
import { extractErrorDetail, plainQueryError } from "@/lib/query-errors";
import {
  downloadCustomReportCsv,
  useAddCard,
  useCreateSavedQuery,
  useDashboards,
  useDeleteSavedQuery,
  useRunAdhocQuery,
  useSavedQuery,
  useSchemaTables,
  useUpdateSavedQuery,
  type ChartType,
  type QueryRunResult,
  type SavedQuery,
} from "@/lib/reports-dashboard-api";

type RunState = {
  status: "idle" | "running" | "done" | "error";
  result: QueryRunResult | null;
  error: string | null;
  elapsedMs: number | null;
};

const IDLE_RUN: RunState = {
  status: "idle",
  result: null,
  error: null,
  elapsedMs: null,
};

export function QueryEditor({ queryId }: { queryId?: string }) {
  const router = useRouter();
  const qc = useQueryClient();
  const { centre } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canWrite = can("reports.custom_report.write");
  const canDelete = can("reports.custom_report.delete");
  const canExport = can("reports.custom_report.export");
  const [exporting, setExporting] = React.useState(false);
  const isNew = !queryId;

  const { data: existing, isLoading: queryLoading } = useSavedQuery(queryId);
  const { data: dashboards = [] } = useDashboards(
    can("reports.dashboard.read"),
  );
  const { data: schemaTables = [] } = useSchemaTables();

  const [name, setName] = React.useState("");
  const [description, setDescription] = React.useState("");
  const [sql, setSql] = React.useState("");
  const [snapshot, setSnapshot] = React.useState<{
    name: string;
    description: string;
    sql: string;
  } | null>(null);
  const [nameError, setNameError] = React.useState(false);
  const [run, setRun] = React.useState<RunState>(IDLE_RUN);
  const [previewType, setPreviewType] = React.useState<ChartType>("table");
  const [pinDashboardId, setPinDashboardId] = React.useState<string | null>(
    null,
  );
  const [pinType, setPinType] = React.useState<ChartType>("table");
  const [deleteOpen, setDeleteOpen] = React.useState(false);
  const [expandedTables, setExpandedTables] = React.useState<Set<string>>(
    new Set(),
  );
  const initialisedRef = React.useRef(false);
  const nameInputRef = React.useRef<HTMLInputElement>(null);

  const createMutation = useCreateSavedQuery();
  const updateMutation = useUpdateSavedQuery(queryId ?? "");
  const deleteMutation = useDeleteSavedQuery();
  const runMutation = useRunAdhocQuery();
  const addCardMutation = useAddCard(pinDashboardId ?? "");

  const dirty = React.useMemo(() => {
    if (isNew) return name !== "" || description !== "" || sql !== "";
    if (!snapshot) return false;
    return (
      name !== snapshot.name ||
      description !== snapshot.description ||
      sql !== snapshot.sql
    );
  }, [isNew, name, description, sql, snapshot]);

  const runQuery = React.useCallback(
    async (sqlText: string) => {
      if (!sqlText.trim()) return;
      setRun((r) => ({ ...r, status: "running", error: null }));
      const started = performance.now();
      try {
        const result = await runMutation.mutateAsync(sqlText);
        setRun({
          status: "done",
          result,
          error: null,
          elapsedMs: performance.now() - started,
        });
      } catch (err) {
        setRun({
          status: "error",
          result: null,
          error: plainQueryError(extractErrorDetail(err)),
          elapsedMs: performance.now() - started,
        });
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  // Initialise the draft from the loaded query and auto-run it once.
  React.useEffect(() => {
    if (!existing || initialisedRef.current) return;
    initialisedRef.current = true;
    setName(existing.name);
    setDescription(existing.description ?? "");
    setSql(existing.sql);
    setSnapshot({
      name: existing.name,
      description: existing.description ?? "",
      sql: existing.sql,
    });
    void runQuery(existing.sql);
  }, [existing, runQuery]);

  async function saveQuery(): Promise<SavedQuery | null> {
    if (!name.trim()) {
      setNameError(true);
      nameInputRef.current?.focus();
      return null;
    }
    setNameError(false);
    if (!sql.trim()) {
      feedback.error("Write the SQL before saving.");
      return null;
    }
    const body = {
      name: name.trim(),
      description: description.trim() || undefined,
      sql: sql.trim(),
    };
    try {
      if (isNew) {
        return await createMutation.mutateAsync(body);
      }
      return await updateMutation.mutateAsync(body);
    } catch {
      feedback.error("Failed to save query.");
      return null;
    }
  }

  async function handleSave() {
    const saved = await saveQuery();
    if (!saved) return;
    if (isNew) {
      feedback.success("Query saved.");
      router.replace(`/reports/queries/${saved.id}/edit`);
    } else {
      setSnapshot({ name, description, sql });
      feedback.success("Changes saved.");
    }
  }

  async function handleSaveAndAdd() {
    if (!pinDashboardId) return;
    const dashboard = dashboards.find((d) => d.id === pinDashboardId);
    let savedId = queryId;
    if (isNew || dirty) {
      const saved = await saveQuery();
      if (!saved) return;
      savedId = saved.id;
    }
    if (!savedId) return;
    try {
      await addCardMutation.mutateAsync({
        saved_query_id: savedId,
        chart_type: pinType,
      });
    } catch {
      feedback.error("Saved, but failed to add the card.");
      return;
    }
    qc.invalidateQueries({
      queryKey: queryKeys.reportsDashboard.query(savedId),
    });
    qc.invalidateQueries({ queryKey: queryKeys.reportsDashboard.queries });
    feedback.success({
      title: `Saved and added to ${dashboard?.name ?? "dashboard"} as a new tab.`,
      action: {
        label: "Open dashboard",
        onClick: () => router.push(`/reports/dashboards/${pinDashboardId}`),
      },
    });
    if (isNew) {
      router.replace(`/reports/queries/${savedId}/edit`);
    } else {
      setSnapshot({ name, description, sql });
    }
  }

  function handleDelete() {
    if (!queryId) return;
    deleteMutation.mutate(queryId, {
      onSuccess: () => {
        feedback.success("Query deleted.");
        router.push("/reports?tab=queries");
      },
      onError: () => feedback.error("Failed to delete query."),
    });
  }

  function toggleTable(tableName: string) {
    setExpandedTables((prev) => {
      const next = new Set(prev);
      if (next.has(tableName)) next.delete(tableName);
      else next.add(tableName);
      return next;
    });
  }

  if (meLoading || (!isNew && queryLoading)) {
    return <div className="page fade-in empty">Loading…</div>;
  }
  if (!canWrite)
    return <div className="page fade-in empty">Permission denied.</div>;
  if (!isNew && !existing)
    return <div className="page fade-in empty">Query not found.</div>;

  const usedOn: SavedQuery["used_on"] = existing?.used_on ?? [];
  const title = name.trim() || (isNew ? "New query" : "Untitled query");
  const saving = createMutation.isPending || updateMutation.isPending;
  const meta =
    run.status === "done" && run.result
      ? `${run.result.row_count} rows · ${((run.elapsedMs ?? 0) / 1000).toFixed(2)} s`
      : null;

  const deleteBody = existing
    ? usedOn.length > 0
      ? `Its cards will also be removed from: ${usedOn.map((u) => u.dashboard_name).join(", ")}. This can’t be undone.`
      : "It isn’t on any dashboard. This can’t be undone."
    : "";

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <Link href="/reports?tab=queries" className="rpt-backlink">
        <Icon name="chevLeft" />
        Reports · Saved queries
      </Link>

      <div className="page-head">
        <div>
          <div className="eyebrow">
            {centre?.name ?? "…"} · Reports · Saved queries
          </div>
          <h1 className="title">{title}</h1>
        </div>
        <div className="rpt-actions">
          {dirty && (
            <span className="rpt-pill rpt-pill-warn">Unsaved changes</span>
          )}
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => router.push("/reports?tab=queries")}
          >
            Close
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={handleSave}
            disabled={saving}
          >
            <Icon name="check" />
            {isNew ? "Save query" : "Save changes"}
          </button>
        </div>
      </div>

      <div className="rpt-editor-layout">
        <div className="rpt-editor-main">
          <section className="rpt-panel" aria-label="SQL">
            <div className="rpt-panel-head">
              <h2>SQL</h2>
              <span className="rpt-meta">
                SELECT only · preview shows the first 100 rows
              </span>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => void runQuery(sql)}
                disabled={run.status === "running" || !sql.trim()}
              >
                <Icon name="play" style={{ width: 14, height: 14 }} />
                {run.status === "running" ? "Running…" : "Run"}
                <span className="rpt-kbd">⌘↵</span>
              </button>
            </div>
            <SqlEditor
              value={sql}
              onChange={setSql}
              onRun={() => void runQuery(sql)}
              autoFocus={isNew}
            />
          </section>

          <section className="rpt-panel" aria-label="Results">
            <div className="rpt-panel-head">
              <h2>Results</h2>
              {meta && <span className="rpt-meta">{meta}</span>}
              <span className="rpt-meta" style={{ marginRight: 0 }}>
                Preview as
              </span>
              <ChartTypeSeg
                value={previewType}
                onChange={setPreviewType}
                ariaLabel="Preview as"
              />
            </div>
            <div className="rpt-panel-body" style={{ minHeight: 180 }}>
              {run.status === "idle" && (
                <div className="rpt-result-idle">
                  Run the query to see its results here.
                </div>
              )}
              {run.status === "running" && (
                <div className="rpt-result-idle">Running…</div>
              )}
              {run.status === "error" && (
                <div className="rpt-error-box" role="alert">
                  <Icon name="alert-triangle" />
                  <div>
                    <strong>The query didn’t run</strong>
                    <div>{run.error}</div>
                  </div>
                </div>
              )}
              {run.status === "done" && run.result && (
                <>
                  <ReportChart
                    result={run.result}
                    chartType={previewType}
                    maxRows={100}
                  />
                  {previewType !== "table" && (
                    <div className="rpt-chart-hint">
                      Bar, line and pie charts use the first column for labels
                      and the second for values.
                    </div>
                  )}
                </>
              )}
            </div>
          </section>
        </div>

        <div className="rpt-inspector">
          <section className="rpt-panel" aria-label="Details">
            <div className="rpt-panel-head">
              <h2>Details</h2>
            </div>
            <div className="rpt-panel-body">
              <div>
                <label className="rpt-label" htmlFor="rpt-query-name">
                  Name
                </label>
                <input
                  ref={nameInputRef}
                  id="rpt-query-name"
                  className={`rpt-input${nameError ? " rpt-invalid" : ""}`}
                  value={name}
                  onChange={(e) => {
                    setName(e.target.value);
                    if (e.target.value.trim()) setNameError(false);
                  }}
                  maxLength={255}
                  placeholder="e.g. Active sevadars by seva area"
                />
                {nameError && (
                  <div className="rpt-field-error">
                    Give the query a name so people can find it.
                  </div>
                )}
              </div>
              <div>
                <label className="rpt-label" htmlFor="rpt-query-desc">
                  Description (optional)
                </label>
                <textarea
                  id="rpt-query-desc"
                  className="rpt-textarea"
                  rows={2}
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="What does it show, and who is it for?"
                />
              </div>
              {!isNew && (canExport || canDelete) && (
                <div style={{ display: "flex", gap: 8 }}>
                  {canExport && (
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      disabled={exporting}
                      onClick={() => {
                        setExporting(true);
                        downloadCustomReportCsv(queryId!)
                          .catch(() =>
                            feedback.error("Failed to export the report."),
                          )
                          .finally(() => setExporting(false));
                      }}
                    >
                      {exporting ? "Exporting…" : "Export CSV"}
                    </button>
                  )}
                  {canDelete && (
                    <button
                      type="button"
                      className="btn rpt-btn-danger-outline btn-sm"
                      onClick={() => setDeleteOpen(true)}
                    >
                      <Icon name="trash-2" style={{ width: 13, height: 13 }} />
                      Delete query
                    </button>
                  )}
                </div>
              )}
            </div>
          </section>

          <section className="rpt-panel" aria-label="On dashboards">
            <div className="rpt-panel-head">
              <h2>On dashboards</h2>
            </div>
            <div className="rpt-panel-body">
              {usedOn.length > 0 ? (
                <>
                  <div style={{ display: "grid", gap: 8 }}>
                    {usedOn.map((u) => (
                      <button
                        key={`${u.dashboard_id}-${u.chart_type}`}
                        type="button"
                        className="rpt-usage-row"
                        onClick={() =>
                          router.push(`/reports/dashboards/${u.dashboard_id}`)
                        }
                      >
                        <Icon name={chartTypeIcon(u.chart_type)} />
                        <span className="rpt-usage-name">
                          {u.dashboard_name}
                        </span>
                        <span className="rpt-meta">
                          {chartTypeLabel(u.chart_type)}
                        </span>
                        <Icon
                          name="chevRight"
                          style={{ width: 14, height: 14 }}
                        />
                      </button>
                    ))}
                  </div>
                  <p className="rpt-meta" style={{ margin: 0 }}>
                    Changes show up on these {usedOn.length} dashboard
                    {usedOn.length === 1 ? "" : "s"} the next time they refresh.
                  </p>
                </>
              ) : (
                <p className="rpt-meta" style={{ margin: 0 }}>
                  {isNew
                    ? "Save the query to use it on a dashboard."
                    : "Not on a dashboard yet."}
                </p>
              )}

              <hr className="rpt-divider" />
              <div>
                <span className="rpt-label">Add to a dashboard</span>
                {dashboards.length === 0 ? (
                  <p className="rpt-meta" style={{ margin: 0 }}>
                    No dashboards yet. Create one from the Reports hub.
                  </p>
                ) : (
                  <div style={{ display: "grid", gap: 10 }}>
                    <div
                      className="rpt-chip-row"
                      role="group"
                      aria-label="Pick a dashboard"
                    >
                      {dashboards.map((d) => (
                        <button
                          key={d.id}
                          type="button"
                          className={`chip${pinDashboardId === d.id ? " on" : ""}`}
                          aria-pressed={pinDashboardId === d.id}
                          onClick={() =>
                            setPinDashboardId(
                              pinDashboardId === d.id ? null : d.id,
                            )
                          }
                        >
                          {d.name}
                        </button>
                      ))}
                    </div>
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 10,
                        flexWrap: "wrap",
                      }}
                    >
                      <ChartTypeSeg
                        iconOnly
                        value={pinType}
                        onChange={setPinType}
                        ariaLabel="Card chart type"
                      />
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        onClick={handleSaveAndAdd}
                        disabled={
                          !pinDashboardId || saving || addCardMutation.isPending
                        }
                      >
                        {isNew || dirty ? "Save and add" : "Add to dashboard"}
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </section>

          <section className="rpt-panel" aria-label="Tables">
            <div className="rpt-panel-head">
              <h2>Tables</h2>
              <span className="rpt-meta">Reference only</span>
            </div>
            <div className="rpt-panel-body">
              <p className="rpt-meta" style={{ margin: 0 }}>
                Read-only. Clicking a table shows its columns; it doesn’t change
                your SQL.
              </p>
              <div>
                {schemaTables.map((t) => {
                  const expanded = expandedTables.has(t.name);
                  return (
                    <div key={t.name} className="rpt-schema-table">
                      <button
                        type="button"
                        className="rpt-schema-head"
                        aria-expanded={expanded}
                        onClick={() => toggleTable(t.name)}
                      >
                        <span className="rpt-schema-name">{t.name}</span>
                        <span className="rpt-meta">
                          {t.columns.length} columns
                        </span>
                        <Icon
                          name={expanded ? "chevDown" : "chevRight"}
                          style={{ width: 14, height: 14 }}
                        />
                      </button>
                      {expanded && (
                        <div className="rpt-schema-cols">
                          {t.columns.join(",  ")}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          </section>
        </div>
      </div>

      <ReportsConfirmDialog
        open={deleteOpen}
        title={existing ? `Delete “${existing.name}”?` : ""}
        body={deleteBody}
        pending={deleteMutation.isPending}
        onConfirm={handleDelete}
        onCancel={() => setDeleteOpen(false)}
      />
    </div>
  );
}
