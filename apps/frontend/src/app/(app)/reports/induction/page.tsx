"use client";

/**
 * Induction Compliance Report — Spec 10. Standalone report, split from the
 * old combined compliance report; no relationship to the Certificate
 * Compliance Report (/reports/certificates). Rows link to the sevadar's
 * Overview tab.
 */
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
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

const filterSelectStyle: React.CSSProperties = {
  padding: "8px 10px",
  border: "1px solid var(--line-strong)",
  borderRadius: 7,
  fontSize: 12.5,
  background: "var(--surface)",
  color: "var(--ink)",
};

function statusBadgeKind(status: string): BadgeKind {
  if (status === "INCOMPLETE") return "danger";
  if (status === "COMPLETE_NO_DATE") return "warn";
  return "ok";
}

export default function InductionReportPage() {
  const router = useRouter();
  const { centre, centreId } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("reports.induction.read");

  const [search, setSearch] = React.useState("");
  const [inductionStatus, setInductionStatus] = React.useState("");
  const [exporting, setExporting] = React.useState(false);

  const filters = { centreId, inductionStatus: inductionStatus || null };
  const { data, isLoading, isError, refetch } = useInductionReport(
    filters,
    canRead,
  );

  async function onExport() {
    setExporting(true);
    try {
      await downloadInductionReportCsv(filters);
      toast.success("Induction compliance CSV downloaded");
    } catch {
      toast.error("Export failed — check export permission / MFA");
    } finally {
      setExporting(false);
    }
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
            style={{ gap: 6, fontSize: 12.5, color: "var(--ink-mute)" }}
          >
            <Icon name="chevLeft" style={{ width: 14, height: 14 }} /> Reports
          </Link>
          <h1 className="title" style={{ marginTop: 8 }}>
            Induction compliance report
          </h1>
          <p className="subtitle">
            {centre?.name ?? "Centre"} — which active sevadars have completed
            induction.
          </p>
        </div>
        <Can permission="reports.induction.export" centreId={centreId}>
          <button
            type="button"
            className="btn btn-ghost"
            disabled={exporting || isLoading}
            onClick={() => void onExport()}
          >
            <Icon name="download" style={{ width: 14, height: 14 }} />
            {exporting ? "Exporting…" : "Download CSV"}
          </button>
        </Can>
      </div>

      <div className="card card-pad" style={{ marginBottom: 16 }}>
        <div
          className="row"
          style={{ gap: 12, flexWrap: "wrap", alignItems: "center" }}
        >
          <div
            className="searchbar"
            style={{ flex: "1 1 auto", maxWidth: "none" }}
          >
            <Icon name="search" />
            <input
              placeholder="Search sevadar…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <select
            style={{ ...filterSelectStyle, flex: "0 0 200px" }}
            value={inductionStatus}
            onChange={(e) => setInductionStatus(e.target.value)}
          >
            {INDUCTION_STATUSES.map((s) => (
              <option key={s.value || "all"} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
          <span
            className="muted"
            style={{ marginLeft: "auto", fontSize: 12, fontWeight: 500 }}
          >
            {summary
              ? `${rows.length.toLocaleString()} of ${summary.row_count.toLocaleString()} results`
              : ""}
          </span>
        </div>
      </div>

      {isError && (
        <div className="empty card card-pad" style={{ marginBottom: 16 }}>
          Could not load report.{" "}
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => void refetch()}
          >
            Retry
          </button>
        </div>
      )}
      {isLoading && <div className="empty card card-pad">Loading…</div>}
      {!isLoading && !isError && rows.length === 0 && (
        <div className="empty card card-pad">
          No sevadars match these filters.
        </div>
      )}

      {!isLoading && rows.length > 0 && (
        <div className="card" style={{ overflow: "auto" }}>
          <table className="tbl">
            <thead>
              <tr>
                <th>Sevadar</th>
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
          </table>
        </div>
      )}
    </div>
  );
}
