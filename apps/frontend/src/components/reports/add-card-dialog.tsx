"use client";

/**
 * Add-card dialog (Custom Reports redesign 1a): pick a saved query, choose
 * how to show it, choose its tab (own new tab by default), preview, add.
 */

import * as React from "react";
import Link from "next/link";
import { createPortal } from "react-dom";
import { Icon } from "@/components/icon";
import { ChartTypeSeg } from "@/components/reports/chart-type-seg";
import { ReportChart } from "@/components/reports/report-chart";
import { feedback } from "@/lib/feedback";
import { extractErrorDetail, plainQueryError } from "@/lib/query-errors";
import {
  useAddCard,
  useRunSavedQuery,
  useSavedQueries,
  type ChartType,
  type DashboardCard,
  type DashboardWithCards,
  type QueryRunResult,
} from "@/lib/reports-dashboard-api";

export function AddCardDialog({
  dashboard,
  onClose,
  onAdded,
}: {
  dashboard: DashboardWithCards;
  onClose: () => void;
  onAdded: (card: DashboardCard) => void;
}) {
  const { data: queries = [] } = useSavedQueries();
  const addCard = useAddCard(dashboard.id);
  const runMutation = useRunSavedQuery();

  const [search, setSearch] = React.useState("");
  const [selectedId, setSelectedId] = React.useState<string | null>(null);
  const [chartType, setChartType] = React.useState<ChartType>("table");
  const [placement, setPlacement] = React.useState<string>("new"); // "new" | tabId
  const [preview, setPreview] = React.useState<QueryRunResult | null>(null);
  const [previewError, setPreviewError] = React.useState<string | null>(null);
  const [previewLoading, setPreviewLoading] = React.useState(false);

  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const selected = queries.find((item) => item.id === selectedId) ?? null;
  const filtered = queries.filter(
    (item) =>
      !search.trim() ||
      item.name.toLowerCase().includes(search.trim().toLowerCase()) ||
      (item.description ?? "")
        .toLowerCase()
        .includes(search.trim().toLowerCase()),
  );

  async function pickQuery(id: string) {
    setSelectedId(id);
    const query = queries.find((item) => item.id === id);
    // Default "Show as" to the type this query already uses elsewhere.
    const usedType = query?.used_on[0]?.chart_type;
    if (
      usedType === "table" ||
      usedType === "bar" ||
      usedType === "line" ||
      usedType === "pie"
    ) {
      setChartType(usedType);
    }
    setPreview(null);
    setPreviewError(null);
    setPreviewLoading(true);
    try {
      const result = await runMutation.mutateAsync(id);
      setPreview(result);
    } catch (err) {
      setPreviewError(plainQueryError(extractErrorDetail(err)));
    } finally {
      setPreviewLoading(false);
    }
  }

  function handleAdd() {
    if (!selected) return;
    addCard.mutate(
      {
        saved_query_id: selected.id,
        chart_type: chartType,
        ...(placement === "new" ? {} : { tab_id: placement }),
      },
      {
        onSuccess: (card) => {
          if (placement === "new") {
            feedback.success(`Added “${selected.name}” as a new tab.`);
          } else {
            const tab = dashboard.tabs.find((t) => t.id === placement);
            feedback.success(`Added to the “${tab?.name ?? "tab"}” tab.`);
          }
          onAdded(card);
          onClose();
        },
        onError: () => feedback.error("Failed to add card."),
      },
    );
  }

  const placementNote =
    placement === "new"
      ? selected
        ? `A tab called “${selected.name}” will be added. You can rename it later.`
        : "The card gets a tab of its own, named after the query."
      : `The card will sit alongside the other cards on “${
          dashboard.tabs.find((t) => t.id === placement)?.name ?? ""
        }”.`;

  return createPortal(
    <div
      className="rpt-modal-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className="rpt-modal rpt-addcard"
        role="dialog"
        aria-modal="true"
        aria-label="Add a card"
      >
        <div className="rpt-addcard-head">
          <h2>Add a card to {dashboard.name}</h2>
          <button
            type="button"
            className="rpt-icon-btn"
            aria-label="Close"
            title="Close"
            onClick={onClose}
          >
            <Icon name="x" />
          </button>
        </div>

        <div className="rpt-addcard-body">
          <div className="rpt-addcard-left">
            <label className="rpt-search" style={{ maxWidth: "none" }}>
              <Icon name="search" />
              <input
                type="search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search saved queries…"
                aria-label="Search saved queries"
              />
            </label>
            <div
              className="rpt-radio-list"
              role="radiogroup"
              aria-label="Saved queries"
            >
              {filtered.length === 0 ? (
                <div className="rpt-empty-cell">
                  {queries.length === 0
                    ? "No saved queries yet."
                    : `No saved queries match “${search.trim()}”.`}
                </div>
              ) : (
                filtered.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    role="radio"
                    aria-checked={selectedId === item.id}
                    className={`rpt-radio-row${selectedId === item.id ? " rpt-selected" : ""}`}
                    onClick={() => void pickQuery(item.id)}
                  >
                    <span className="rpt-radio-dot" aria-hidden="true" />
                    <span className="rpt-radio-main">
                      <span className="rpt-radio-name">{item.name}</span>
                      <span
                        className="rpt-ellipsis rpt-reg-sub"
                        style={{ display: "block" }}
                      >
                        {item.used_on.length > 0
                          ? `on ${item.used_on.length} dashboard${item.used_on.length === 1 ? "" : "s"}`
                          : "Not on a dashboard"}
                        {item.description ? ` · ${item.description}` : ""}
                      </span>
                    </span>
                  </button>
                ))
              )}
            </div>
            <Link
              href="/reports/queries/new"
              className="rpt-usage-link"
              style={{ fontSize: 13.5 }}
            >
              Write a new query
            </Link>
          </div>

          <div className="rpt-addcard-right">
            <div>
              <span className="rpt-label">Show as</span>
              <ChartTypeSeg
                value={chartType}
                onChange={setChartType}
                ariaLabel="Show as"
              />
            </div>
            <div>
              <span className="rpt-label">Put it on</span>
              <div style={{ display: "grid", gap: 8 }}>
                <button
                  type="button"
                  role="radio"
                  aria-checked={placement === "new"}
                  className={`rpt-radio-row${placement === "new" ? " rpt-selected" : ""}`}
                  style={{ border: "1px solid var(--field-rule)" }}
                  onClick={() => setPlacement("new")}
                >
                  <span className="rpt-radio-dot" aria-hidden="true" />
                  <span className="rpt-radio-name">
                    Its own new tab (default)
                  </span>
                </button>
                {dashboard.tabs.length > 0 && (
                  <>
                    <span className="rpt-meta">
                      Or add it to an existing tab
                    </span>
                    <div
                      className="rpt-chip-row"
                      role="radiogroup"
                      aria-label="Existing tabs"
                    >
                      {dashboard.tabs.map((t) => (
                        <button
                          key={t.id}
                          type="button"
                          role="radio"
                          aria-checked={placement === t.id}
                          className={`chip${placement === t.id ? " on" : ""}`}
                          onClick={() => setPlacement(t.id)}
                        >
                          {t.name}
                        </button>
                      ))}
                    </div>
                  </>
                )}
                <span className="rpt-meta">{placementNote}</span>
              </div>
            </div>
            <div>
              <span className="rpt-label">Preview</span>
              <div className="rpt-preview">
                {!selected ? (
                  <div className="rpt-preview-empty">
                    Pick a query to preview the card.
                  </div>
                ) : previewLoading ? (
                  <div className="rpt-preview-empty">Running…</div>
                ) : previewError ? (
                  <div className="rpt-error-box" role="alert">
                    <Icon name="alert-triangle" />
                    <div>
                      <strong>The query didn’t run</strong>
                      <div>{previewError}</div>
                    </div>
                  </div>
                ) : preview ? (
                  <ReportChart
                    result={preview}
                    chartType={chartType}
                    maxRows={5}
                  />
                ) : null}
              </div>
            </div>
          </div>
        </div>

        <div className="rpt-addcard-foot">
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={handleAdd}
            disabled={!selected || addCard.isPending}
            style={!selected ? { opacity: 0.55 } : undefined}
          >
            Add card
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
