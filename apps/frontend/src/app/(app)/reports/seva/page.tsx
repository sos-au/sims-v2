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
  const { centreId } = useCentre();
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
    return <div style={{ padding: 24, color: "var(--muted)" }}>Loading…</div>;
  }
  if (!canRead) {
    return (
      <div style={{ padding: 24 }}>
        <p style={{ color: "var(--muted)" }}>
          You do not have permission to view the seva report.
        </p>
        <Link href="/reports">← Reports</Link>
      </div>
    );
  }

  const rows = data?.rows ?? [];
  const certCols = data?.certificate_columns ?? [];
  const summary = data?.summary;

  return (
    <div style={{ padding: "20px 24px 48px" }}>
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "space-between",
          gap: 16,
          marginBottom: 16,
        }}
      >
        <div>
          <Link
            href="/reports"
            style={{
              fontSize: 13,
              color: "var(--muted)",
              textDecoration: "none",
            }}
          >
            ← Reports
          </Link>
          <h1 style={{ fontSize: 22, margin: "6px 0 0" }}>Seva report</h1>
          <p style={{ margin: "6px 0 0", color: "var(--muted)", fontSize: 13 }}>
            Active seva assignments with category, area, team, role and dynamic
            certificate columns (types flagged show-on-report).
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
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))",
          gap: 12,
          marginBottom: 16,
          maxWidth: 360,
        }}
      >
        <Field label="Role">
          <select
            style={inputStyle}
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
      </div>

      {summary && (
        <p style={{ fontSize: 13, color: "var(--muted)", marginBottom: 12 }}>
          {summary.truncated
            ? `${summary.row_count} of ${summary.total_count}`
            : summary.row_count}{" "}
          assignment{summary.row_count === 1 ? "" : "s"}
          {certCols.length
            ? ` · ${certCols.length} certificate column${certCols.length === 1 ? "" : "s"}`
            : null}
        </p>
      )}
      {summary?.truncated && (
        <p style={{ color: "var(--muted)", fontSize: 13, marginBottom: 12 }}>
          Report is limited to first {summary.row_count} assignments.
        </p>
      )}

      {isLoading ? (
        <p style={{ color: "var(--muted)" }}>Loading…</p>
      ) : isError ? (
        <p style={{ color: "var(--discont)" }}>
          Could not load report.{" "}
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => void refetch()}
          >
            Retry
          </button>
        </p>
      ) : rows.length === 0 ? (
        <p style={{ color: "var(--muted)" }}>
          No active seva assignments in scope.
        </p>
      ) : (
        <div style={{ overflowX: "auto" }}>
          <table
            style={{
              width: "100%",
              borderCollapse: "collapse",
              fontSize: 13,
            }}
          >
            <thead>
              <tr
                style={{
                  textAlign: "left",
                  borderBottom: "1px solid var(--line)",
                }}
              >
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
                  <th
                    key={h}
                    style={{ padding: "8px 10px", whiteSpace: "nowrap" }}
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr
                  key={r.seva_id}
                  style={{ borderBottom: "1px solid var(--line)" }}
                >
                  <td style={{ padding: "8px 10px" }}>{r.serial_no}</td>
                  <td style={{ padding: "8px 10px" }}>{r.title ?? "—"}</td>
                  <td style={{ padding: "8px 10px" }}>
                    <Link href={`/sevadars/${r.sevadar_id}`}>
                      {r.first_name ?? "—"}
                    </Link>
                  </td>
                  <td style={{ padding: "8px 10px" }}>{r.last_name ?? "—"}</td>
                  <td style={{ padding: "8px 10px" }}>{r.centre_name}</td>
                  <td style={{ padding: "8px 10px" }}>{r.suburb ?? "—"}</td>
                  <td style={{ padding: "8px 10px" }}>{r.category_name}</td>
                  <td style={{ padding: "8px 10px" }}>{r.area_name}</td>
                  <td style={{ padding: "8px 10px" }}>{r.team_name}</td>
                  <td style={{ padding: "8px 10px" }}>{r.role}</td>
                  <td style={{ padding: "8px 10px" }}>{r.in_seva_since}</td>
                  <td style={{ padding: "8px 10px" }}>{r.mobile ?? "—"}</td>
                  <td style={{ padding: "8px 10px" }}>{r.email ?? "—"}</td>
                  {certCols.map((c) => {
                    const cell = r.certificates[c];
                    return (
                      <React.Fragment key={`${r.seva_id}-${c}`}>
                        <td style={{ padding: "8px 10px" }}>
                          {cell?.id_number ?? "—"}
                        </td>
                        <td style={{ padding: "8px 10px" }}>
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
