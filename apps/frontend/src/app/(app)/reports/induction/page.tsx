"use client";

/**
 * Induction Compliance Report — Spec 10. Standalone report, split from the
 * old combined compliance report; no relationship to the Certificate
 * Compliance Report (/reports/certificates). Rows link to the sevadar's
 * Overview tab.
 */
import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { feedback } from "@/lib/feedback";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { Avatar, Badge } from "@/components/primitives";
import type { BadgeKind } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import {
  downloadInductionReportCsv,
  useInductionReport,
} from "@/lib/induction-report-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { formatDisplayDate } from "@/lib/utils";

const INDUCTION_STATUSES = [
  { value: "", label: "All statuses" },
  { value: "INCOMPLETE", label: "Incomplete" },
  { value: "COMPLETE_NO_DATE", label: "Complete (no date)" },
  { value: "COMPLETE", label: "Complete" },
] as const;

function statusBadgeKind(status: string): BadgeKind {
  if (status === "INCOMPLETE") return "danger";
  if (status === "COMPLETE_NO_DATE") return "warn";
  return "ok";
}

export default function InductionReportPage() {
  const router = useRouter();
  const { centre, centreId, isAllCentres } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("reports.induction.read");

  const [search, setSearch] = React.useState("");
  const [inductionStatus, setInductionStatus] = React.useState("");
  const [exporting, setExporting] = React.useState(false);

  const filters = {
    centreId,
    allCentres: isAllCentres,
    inductionStatus: inductionStatus || null,
  };
  const { data, isLoading, isError, refetch } = useInductionReport(
    filters,
    canRead,
  );

  async function onExport() {
    setExporting(true);
    try {
      await downloadInductionReportCsv(filters);
      feedback.success("Induction compliance CSV downloaded");
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: "Could not export induction report",
        description: "Check export permission or MFA, then try again.",
      });
    } finally {
      setExporting(false);
    }
  }

  function clearAllFilters() {
    setSearch("");
    setInductionStatus("");
  }

  if (meLoading) {
    return <div className="page fade-in empty">Loading…</div>;
  }
  if (!canRead) {
    return (
      <div className="page fade-in">
        <p className="subtitle">
          You need <code>reports.induction.read</code> to view this report.
        </p>
        <Link className="btn btn-ghost btn-sm" href="/reports">
          <Icon name="chevLeft" style={{ width: 14, height: 14 }} /> Reports
        </Link>
      </div>
    );
  }

  const allRows = data?.rows ?? [];
  const q = search.trim().toLowerCase();
  const rows = q
    ? allRows.filter((r) =>
        [r.first_name, r.last_name]
          .filter(Boolean)
          .join(" ")
          .toLowerCase()
          .includes(q),
      )
    : allRows;
  const summary = data?.summary;

  return (
    <div className="page page-wide fade-in">
      <div className="page-head">
        <div>
          <Link
            href="/reports"
            className="row"
            style={{ gap: 6, fontSize: 12.5 }}
          >
            <Icon name="chevLeft" style={{ width: 14, height: 14 }} /> Reports
          </Link>
          <h1 className="title" style={{ marginTop: 8 }}>
            Induction Compliance Report
          </h1>
          <p className="subtitle">
            {centre?.name ?? "Centre"} — which active sevadars have completed
            induction.
          </p>
        </div>
        <Can permission="reports.induction.export" centreId={centreId}>
          <SimsActionButton
            type="button"
            className="btn btn-ghost"
            disabled={exporting || isLoading}
            onClick={() => void onExport()}
          >
            <Icon name="download" style={{ width: 14, height: 14 }} />
            {exporting ? "Exporting…" : "Download CSV"}
          </SimsActionButton>
        </Can>
      </div>

      <SimsSurface className="card card-pad" style={{ marginBottom: 16 }}>
        <div className="list-toolbar">
          <div className="searchbar list-toolbar-search">
            <Icon name="search" />
            <input
              placeholder="Search sevadar…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <select
            className="toolbar-select"
            value={inductionStatus}
            onChange={(e) => setInductionStatus(e.target.value)}
          >
            {INDUCTION_STATUSES.map((s) => (
              <option key={s.value || "all"} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={clearAllFilters}
          >
            Clear All
          </SimsActionButton>
          <span className="muted list-toolbar-results">
            {summary
              ? `${rows.length.toLocaleString()} of ${summary.row_count.toLocaleString()} results`
              : ""}
          </span>
        </div>
      </SimsSurface>

      {isError && (
        <SimsSurface
          className="empty card card-pad"
          style={{ marginBottom: 16 }}
        >
          Could not load report.{" "}
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => void refetch()}
          >
            Retry
          </SimsActionButton>
        </SimsSurface>
      )}
      {isLoading && (
        <SimsSurface className="empty card card-pad">Loading…</SimsSurface>
      )}
      {!isLoading && !isError && rows.length === 0 && (
        <SimsSurface className="empty card card-pad">
          No sevadars match these filters.
        </SimsSurface>
      )}

      {!isLoading && rows.length > 0 && (
        <SimsSurface className="card" style={{ overflow: "auto" }}>
          <SimsRecordsTable className="tbl">
            <thead>
              <tr>
                <th>Sevadar</th>
                <th>Phone</th>
                <th>Status</th>
                <th>Completed on</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const name =
                  [r.first_name, r.last_name].filter(Boolean).join(" ") || "—";
                return (
                  <tr
                    key={r.sevadar_id}
                    onClick={() => router.push(`/sevadars/${r.sevadar_id}`)}
                  >
                    <td>
                      <div className="row" style={{ gap: 10 }}>
                        <Avatar name={name} size={26} />
                        <b style={{ color: "var(--indigo)" }}>{name}</b>
                      </div>
                    </td>
                    <td className="faint">{r.phone || "—"}</td>
                    <td>
                      <Badge kind={statusBadgeKind(r.status)}>{r.status}</Badge>
                    </td>
                    <td className="faint">
                      {r.induction_completed_at
                        ? (formatDisplayDate(r.induction_completed_at) ?? "—")
                        : "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </SimsRecordsTable>
        </SimsSurface>
      )}
    </div>
  );
}
