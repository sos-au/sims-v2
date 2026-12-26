"use client";

/**
 * Settings → Activity log.
 *
 * Bounded, site-scoped audit explorer with selective access evidence on
 * investigative queries and redacted CSV/JSON export (Plan 10 Package 4).
 */
import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import { ScrollCue } from "@/components/scroll-cue";
import * as React from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  downloadAuditExport,
  useAuditFilterOptions,
  useAuditLog,
} from "@/lib/audit-log-api";
import { displayCell, displayCorrelation } from "@/lib/audit-display";
import { formatDisplayDateTime } from "@/lib/utils";

const inputStyle: React.CSSProperties = {
  height: 34,
  padding: "0 10px",
  borderRadius: 9,
  border: "1px solid var(--line)",
  background: "var(--surface)",
  fontSize: 13,
  color: "var(--ink)",
};

const PAGE_SIZE = 50;
const MAX_AUDIT_OFFSET = 100_000;

function clampedCell(value: string | null | undefined) {
  const text = displayCell(value);
  return (
    <span className="activity-log-cell" title={text}>
      {text}
    </span>
  );
}

export default function ActivityLogPage() {
  const search = useSearchParams();
  // A record's "History" / "Audit trail" link lands here with
  // ?entity_type=&entity_reference= (see auditLogHref in lib/audit-display.ts).
  // Keying the inner view by the incoming scope forces a clean remount
  // (fresh filter state) if the user follows a "History" link for a
  // *different* record while this page is already open — Next's app router
  // otherwise keeps this page instance mounted across such navigations.
  const key = `${search.get("entity_type") ?? ""}:${search.get("entity_reference") ?? ""}:${search.get("entity_id") ? "legacy" : ""}`;
  return <ActivityLogView key={key} />;
}

function ActivityLogView() {
  const { can, isLoading: meLoading } = useCurrentUser();
  const { centreId } = useCentre();
  const search = useSearchParams();
  const scopedEntityType = search.get("entity_type") ?? "";
  const legacyEntityId = search.get("entity_id");
  const scopedEntityReference = search.get("entity_reference") ?? "";
  const isRecordScoped = Boolean(scopedEntityType && scopedEntityReference);
  const hasLegacyScope = Boolean(legacyEntityId);
  const requestedCentreId = search.get("centre_id");
  const auditCentreId =
    isRecordScoped && !requestedCentreId ? null : requestedCentreId || centreId;

  // A record's "History" / "Audit trail" link lands here with
  // ?entity_type=&entity_reference= (see auditLogHref in lib/audit-display.ts).
  // When both are present the view is locked to that one record — the
  // entity-type/entity-reference controls become a fixed banner instead of editable
  // filters, so the scope can't be silently broadened by mistake. Leaving the
  // record-scoped view is an explicit action ("View all activity"), not the
  // default.
  const [entityType, setEntityType] = React.useState(scopedEntityType);
  const [entityReference, setEntityReference] = React.useState(
    scopedEntityReference,
  );
  const [eventClass, setEventClass] = React.useState("");
  const [action, setAction] = React.useState("");
  const [source, setSource] = React.useState("");
  const [correlationId, setCorrelationId] = React.useState("");

  const [paging, setPaging] = React.useState<{
    key: string;
    offset: number;
    snapshotAt?: string;
  }>({ key: "", offset: 0 });
  const [exporting, setExporting] = React.useState<"csv" | "json" | null>(null);
  const [exportError, setExportError] = React.useState<string | null>(null);

  const filterKey = JSON.stringify([
    auditCentreId ?? "",
    entityType,
    entityReference,
    eventClass,
    action,
    source,
    correlationId,
  ]);
  const offset = paging.key === filterKey ? paging.offset : 0;
  const snapshotAt = paging.key === filterKey ? paging.snapshotAt : undefined;

  const filterOptions = useAuditFilterOptions(
    !meLoading && can("audit.read") && !hasLegacyScope,
  ).data;
  const entityOptions = filterOptions?.entity_types ?? [];

  const { data, isError, isLoading } = useAuditLog({
    centreId: auditCentreId,
    entityType,
    entityReference: entityReference || undefined,
    eventClass: eventClass || undefined,
    action: action || undefined,
    source: source || undefined,
    correlationId: correlationId || undefined,
    limit: PAGE_SIZE,
    offset,
    snapshotAt,
    enabled: !meLoading && can("audit.read") && !hasLegacyScope,
  });

  const setOffset = (next: number) =>
    setPaging((current) => ({
      key: filterKey,
      offset: next,
      snapshotAt:
        current.key === filterKey ? current.snapshotAt : data?.snapshot_at,
    }));

  function clearAllFilters() {
    if (!isRecordScoped) {
      setEntityType("");
      setEntityReference("");
    }
    setEventClass("");
    setAction("");
    setSource("");
    setCorrelationId("");
    setPaging({ key: "", offset: 0 });
  }

  if (meLoading) return null;

  if (!can("audit.read")) {
    return (
      <SimsSurface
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
      </SimsSurface>
    );
  }

  if (hasLegacyScope) {
    return (
      <SimsSurface
        className="card card-pad"
        style={{ maxWidth: 620, margin: "40px auto" }}
      >
        <h1 style={{ fontSize: 18, fontWeight: 800 }}>History link expired</h1>
        <p className="faint" style={{ marginTop: 8 }}>
          Open History again from its record page to use its current human
          reference.
        </p>
      </SimsSurface>
    );
  }

  const items = data?.items ?? [];
  const scopedName =
    entityOptions.find((o) => o.value === scopedEntityType)?.label ??
    items[0]?.entity_label ??
    "record";
  const total = data?.total ?? 0;
  const page = Math.floor(offset / PAGE_SIZE) + 1;
  const pageCount = Math.max(
    1,
    Math.min(
      Math.ceil(total / PAGE_SIZE),
      Math.floor(MAX_AUDIT_OFFSET / PAGE_SIZE) + 1,
    ),
  );
  const offsetLimitReached =
    offset >= MAX_AUDIT_OFFSET && total > offset + items.length;
  async function onExport(format: "csv" | "json") {
    setExportError(null);
    setExporting(format);
    try {
      await downloadAuditExport({
        centreId: auditCentreId,
        entityType,
        entityReference: entityReference || undefined,
        eventClass: eventClass || undefined,
        action: action || undefined,
        source: source || undefined,
        correlationId: correlationId || undefined,
        format,
        limit: 500,
      });
    } catch {
      setExportError("Export failed. Try again or narrow the filters.");
    } finally {
      setExporting(null);
    }
  }

  return (
    <div className="page fade-in field-sheet field-sheet-list settings-list-page">
      <div className="page-head">
        <div>
          <h1 className="title">
            {isRecordScoped ? "Record History" : "Activity Log"}
          </h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            {isRecordScoped
              ? `Change history for this ${scopedName === "record" ? "record" : `${scopedName} record`}`
              : "Site-scoped change history with redacted evidence export"}
          </p>
        </div>
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <SimsActionButton
            type="button"
            className="btn"
            disabled={!!exporting}
            onClick={() => void onExport("csv")}
          >
            {exporting === "csv" ? "Exporting…" : "Export CSV"}
          </SimsActionButton>
          <SimsActionButton
            type="button"
            className="btn"
            disabled={!!exporting}
            onClick={() => void onExport("json")}
          >
            {exporting === "json" ? "Exporting…" : "Export JSON"}
          </SimsActionButton>
        </div>
      </div>

      {exportError && (
        <p
          className="faint"
          style={{ color: "var(--danger)", marginBottom: 12 }}
        >
          {exportError}
        </p>
      )}

      {isError && (
        <p
          className="faint"
          style={{ color: "var(--danger)", marginBottom: 12 }}
        >
          Activity log could not load. Narrow filters and try again.
        </p>
      )}

      <SimsSurface className="card card-pad" style={{ marginBottom: 18 }}>
        {isRecordScoped && (
          <div
            className="row"
            style={{
              gap: 10,
              alignItems: "center",
              justifyContent: "space-between",
              marginBottom: 12,
              paddingBottom: 12,
              borderBottom: "1px solid var(--line)",
            }}
          >
            <span style={{ fontSize: 13 }}>
              Showing history for <strong>{scopedName}</strong>{" "}
              <span className="faint">
                {items[0]?.entity_reference ??
                  scopedEntityReference ??
                  "No reference recorded"}
              </span>
            </span>
            <Link
              className="btn btn-ghost btn-sm"
              href="/settings/activity-log"
            >
              View all activity
            </Link>
          </div>
        )}
        <div
          className="row"
          style={{ gap: 10, flexWrap: "wrap", alignItems: "center" }}
        >
          <select
            aria-label="Filter by record type"
            style={inputStyle}
            value={entityType}
            disabled={isRecordScoped}
            onChange={(e) => setEntityType(e.target.value)}
          >
            <option value="">All records</option>
            {entityOptions.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by kind of activity"
            style={inputStyle}
            value={eventClass}
            onChange={(e) => setEventClass(e.target.value)}
          >
            <option value="">All kinds of activity</option>
            {(filterOptions?.event_classes ?? []).map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by action"
            style={inputStyle}
            value={action}
            onChange={(e) => setAction(e.target.value)}
          >
            <option value="">All actions</option>
            {(filterOptions?.actions ?? []).map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by source"
            style={inputStyle}
            value={source}
            onChange={(e) => setSource(e.target.value)}
          >
            <option value="">All sources</option>
            {(filterOptions?.sources ?? []).map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
          <input
            type="text"
            aria-label="Search by card ID, name or reference"
            placeholder="Card ID, name or reference"
            style={{ ...inputStyle, width: 260 }}
            value={entityReference}
            maxLength={255}
            disabled={isRecordScoped}
            onChange={(e) => setEntityReference(e.target.value)}
          />
          <input
            type="text"
            aria-label="Filter by correlation ID"
            placeholder="Filter by correlation ID"
            style={{ ...inputStyle, width: 260 }}
            value={correlationId}
            maxLength={64}
            onChange={(e) => setCorrelationId(e.target.value)}
          />
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={clearAllFilters}
          >
            Clear All
          </SimsActionButton>
        </div>
      </SimsSurface>

      {/* Eleven columns fit a 1440px screen; on a narrower one the table
          scrolls inside its card (see .activity-log-tbl). */}
      <SimsSurface className="card" style={{ overflow: "hidden" }}>
        <ScrollCue>
          <SimsRecordsTable className="tbl activity-log-tbl">
            <thead>
              <tr>
                <th style={{ whiteSpace: "nowrap", minWidth: 150 }}>When</th>
                <th>Record</th>
                <th>Action</th>
                <th>Kind</th>
                <th>Source</th>
                <th>Field</th>
                <th>Old</th>
                <th>New</th>
                <th>Reason</th>
                <th>Reference code</th>
                <th>By</th>
              </tr>
            </thead>
            <tbody>
              {isLoading && (
                <tr>
                  <td colSpan={11} className="faint" style={{ padding: 16 }}>
                    Loading…
                  </td>
                </tr>
              )}
              {!isLoading && !isError && items.length === 0 && (
                <tr>
                  <td colSpan={11} className="faint" style={{ padding: 16 }}>
                    No activity recorded yet.
                  </td>
                </tr>
              )}
              {items.map((it, index) => (
                <tr key={`${it.created_at}-${index}`}>
                  <td className="faint" style={{ whiteSpace: "nowrap" }}>
                    {formatDisplayDateTime(it.created_at) ?? "—"}
                  </td>
                  <td>
                    <div>{displayCell(it.entity_label)}</div>
                    <div className="faint" style={{ fontSize: 12 }}>
                      {displayCell(it.entity_reference)}
                    </div>
                  </td>
                  <td>{displayCell(it.action_label)}</td>
                  <td className="faint">{displayCell(it.class_label)}</td>
                  <td className="faint">{displayCell(it.source_label)}</td>
                  <td>{displayCell(it.field_label)}</td>
                  <td className="faint">{clampedCell(it.old_display)}</td>
                  <td>{clampedCell(it.new_display)}</td>
                  <td className="faint">{clampedCell(it.reason_display)}</td>
                  <td className="faint">
                    {displayCorrelation(it.correlation_id)}
                  </td>
                  <td>{it.actor_name || "—"}</td>
                </tr>
              ))}
            </tbody>
          </SimsRecordsTable>
        </ScrollCue>
      </SimsSurface>

      {offsetLimitReached && (
        <p className="faint" style={{ marginTop: 12 }} role="status">
          Results are capped at 100,050 rows. Narrow filters to view older
          activity.
        </p>
      )}

      <div
        className="row"
        style={{
          gap: 10,
          marginTop: 12,
          justifyContent: "flex-end",
          alignItems: "center",
        }}
      >
        <span className="faint" style={{ fontSize: 12 }}>
          Page {page} of {pageCount}
        </span>
        <SimsActionButton
          type="button"
          className="btn"
          disabled={offset <= 0 || isLoading}
          onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
        >
          Previous
        </SimsActionButton>
        <SimsActionButton
          type="button"
          className="btn"
          disabled={
            offset >= MAX_AUDIT_OFFSET ||
            offset + PAGE_SIZE >= total ||
            isLoading
          }
          onClick={() =>
            setOffset(Math.min(MAX_AUDIT_OFFSET, offset + PAGE_SIZE))
          }
        >
          Next
        </SimsActionButton>
      </div>
    </div>
  );
}
