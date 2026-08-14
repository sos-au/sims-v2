"use client";

/**
 * Seva Report — Spec 10 RPT-04 (v1 Seva Report with dynamic certificate columns).
 */
import * as React from "react";
import Link from "next/link";
import { toast } from "sonner";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { Field, inputStyle } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { downloadSevaReportCsv, useSevaReport } from "@/lib/seva-report-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { formatDisplayDate } from "@/lib/utils";

const ROLES = [
  { value: "", label: "Any role" },
  { value: "SEVADAR", label: "Sevadar" },
  { value: "LEAD", label: "Lead" },
  { value: "COORDINATOR", label: "Coordinator" },
  { value: "ASSISTANT_COORDINATOR", label: "Assistant coordinator" },
] as const;

export default function SevaReportPage() {
  const { centre, centreId } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("reports.seva.read");

  const [role, setRole] = React.useState("");
  const [exporting, setExporting] = React.useState(false);

  const filters = {
    centreId,
    role: role || null,
  };

  const { data, isLoading, isError, refetch } = useSevaReport(filters, canRead);

  async function onExport() {
    setExporting(true);
    try {
      await downloadSevaReportCsv(filters);
      toast.success("Seva report CSV downloaded");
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
          You do not have permission to view the seva report.
        </p>
        <Link className="btn btn-ghost btn-sm" href="/reports">
          <Icon name="chevLeft" style={{ width: 14, height: 14 }} /> Reports
        </Link>
      </div>
    );
  }

  const rows = data?.rows ?? [];
  const certCols = data?.certificate_columns ?? [];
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
            Seva report
          </h1>
          <p className="subtitle">
            {centre?.name ?? "Centre"} — active seva assignments with category,
            area, team, role and dynamic certificate columns.
          </p>
        </div>
        <Can permission="reports.seva.export" centreId={centreId}>
          <button
            type="button"
            className="btn btn-soft"
            disabled={exporting || isLoading}
            onClick={() => void onExport()}
          >
            <Icon name="download" style={{ width: 14, height: 14 }} />
            {exporting ? "Exporting…" : "Export CSV"}
          </button>
        </Can>
      </div>

      <div
        className="card card-pad"
        style={{
          display: "flex",
          gap: 14,
          alignItems: "center",
          flexWrap: "wrap",
          marginBottom: 16,
        }}
      >
        <Field label="Role">
          <select
            style={{ ...inputStyle, minWidth: 200 }}
            value={role}
            onChange={(e) => setRole(e.target.value)}
          >
            {ROLES.map((r) => (
              <option key={r.value || "any"} value={r.value}>
                {r.label}
              </option>
            ))}
          </select>
        </Field>
        <span
          className="muted"
          style={{ marginLeft: "auto", fontSize: 13, fontWeight: 600 }}
        >
          {summary
            ? `${summary.truncated ? `${summary.row_count} of ${summary.total_count}` : summary.row_count} assignment${summary.row_count === 1 ? "" : "s"}${certCols.length ? ` · ${certCols.length} certificate column${certCols.length === 1 ? "" : "s"}` : ""}`
            : ""}
        </span>
      </div>
      {summary?.truncated && (
        <div className="faint" style={{ fontSize: 13, marginBottom: 12 }}>
          Report is limited to first {summary.row_count} assignments.
        </div>
      )}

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
          No active seva assignments in scope.
        </div>
      )}

      {!isLoading && rows.length > 0 && (
        <div className="card" style={{ overflow: "auto" }}>
          <table className="tbl">
            <thead>
              <tr>
                {[
                  "#",
                  "Title",
                  "First",
                  "Last",
                  "Centre",
                  "Suburb",
                  "Category",
                  "Area",
                  "Team",
                  "Role",
                  "In seva since",
                  "Mobile",
                  "Email",
                  ...certCols.flatMap((c) => [c, `${c} expiry`]),
                ].map((h) => (
                  <th key={h} style={{ whiteSpace: "nowrap" }}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.seva_id} style={{ cursor: "default" }}>
                  <td>{r.serial_no}</td>
                  <td>{r.title ?? "—"}</td>
                  <td>
                    <Link href={`/sevadars/${r.sevadar_id}`}>
                      {r.first_name ?? "—"}
                    </Link>
                  </td>
                  <td>{r.last_name ?? "—"}</td>
                  <td>{r.centre_name}</td>
                  <td>{r.suburb ?? "—"}</td>
                  <td>{r.category_name}</td>
                  <td>{r.area_name}</td>
                  <td>{r.team_name}</td>
                  <td>{r.role}</td>
                  <td>{r.in_seva_since}</td>
                  <td>{r.mobile ?? "—"}</td>
                  <td>{r.email ?? "—"}</td>
                  {certCols.map((c) => {
                    const cell = r.certificates[c];
                    return (
                      <React.Fragment key={`${r.seva_id}-${c}`}>
                        <td>{cell?.id_number ?? "—"}</td>
                        <td>
                          {cell?.expiry_date
                            ? formatDisplayDate(cell.expiry_date)
                            : "—"}
                        </td>
                      </React.Fragment>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
