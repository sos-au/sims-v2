"use client";

/**
 * Induction + certificate compliance report — centre-scoped overdue/expiring view + CSV.
 */
import * as React from "react";
import Link from "next/link";
import { toast } from "sonner";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { Field, inputStyle } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { useCertificateTypes } from "@/lib/certificate-types-api";
import {
  downloadComplianceCsv,
  useComplianceReport,
} from "@/lib/compliance-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { formatDisplayDate } from "@/lib/utils";

const DEFAULT_CERTIFICATE_CODE = "WWCC";

const CERT_STATUSES = [
  "",
  "EXPIRED",
  "EXPIRING",
  "VALID",
  "MISSING",
  "NONE",
] as const;
const INDUCTION_STATUSES = [
  "",
  "INCOMPLETE",
  "COMPLETE_NO_DATE",
  "COMPLETE",
] as const;

function tone(status: string): React.CSSProperties {
  if (status === "EXPIRED" || status === "INCOMPLETE" || status === "MISSING") {
    return { color: "var(--discont)", fontWeight: 600 };
  }
  if (status === "EXPIRING" || status === "COMPLETE_NO_DATE") {
    return { color: "var(--warn)", fontWeight: 600 };
  }
  return { color: "var(--ink-soft)" };
}

export default function ComplianceReportPage() {
  const { centre, centreId } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("reports.compliance.read");

  const [leadDays, setLeadDays] = React.useState(30);
  const [certificateCode, setCertificateCode] = React.useState(
    DEFAULT_CERTIFICATE_CODE,
  );
  const [inductionStatus, setInductionStatus] = React.useState("");
  const [certificateStatus, setCertificateStatus] = React.useState("");
  const [exporting, setExporting] = React.useState(false);

  const { data: certTypes = [] } = useCertificateTypes(centreId);
  const codedCertTypes = React.useMemo(
    () => certTypes.filter((t) => t.is_active && t.code),
    [certTypes],
  );

  const resolvedCertificateCode = React.useMemo(() => {
    if (codedCertTypes.length === 0) {
      return certificateCode || DEFAULT_CERTIFICATE_CODE;
    }
    if (codedCertTypes.some((t) => t.code === certificateCode)) {
      return certificateCode;
    }
    const wwcc = codedCertTypes.find(
      (t) => t.code === DEFAULT_CERTIFICATE_CODE,
    );
    return wwcc?.code ?? codedCertTypes[0].code ?? DEFAULT_CERTIFICATE_CODE;
  }, [certificateCode, codedCertTypes]);

  const selectedCertType = codedCertTypes.find(
    (t) => t.code === resolvedCertificateCode,
  );

  const filters = {
    centreId,
    certificateCode: resolvedCertificateCode,
    leadDays,
    inductionStatus: inductionStatus || null,
    certificateStatus: certificateStatus || null,
  };

  const { data, isLoading, isError, refetch } = useComplianceReport(
    filters,
    canRead,
  );

  async function onExport() {
    setExporting(true);
    try {
      await downloadComplianceCsv(filters);
      toast.success("Compliance CSV downloaded");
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
        <h1 style={{ fontSize: 22, margin: "0 0 8px" }}>Compliance report</h1>
        <p style={{ color: "var(--muted)", maxWidth: 480 }}>
          You need <code>reports.compliance.read</code> to view this report.
        </p>
      </div>
    );
  }

  const summary = data?.summary;
  const certificateLabel =
    selectedCertType?.name ??
    summary?.certificate_code ??
    resolvedCertificateCode;
  const inductionRows = data?.induction_rows ?? [];
  const certificateRows = data?.certificate_rows ?? [];

  return (
    <div style={{ padding: "20px 24px 48px", maxWidth: 1100 }}>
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
          <div className="row" style={{ gap: 8, marginBottom: 8 }}>
            <Link className="btn btn-ghost btn-sm" href="/reports">
              <Icon name="chevLeft" style={{ width: 14, height: 14 }} /> Reports
            </Link>
          </div>
          <h1 style={{ fontSize: 22, margin: 0 }}>
            Induction &amp; certificate compliance
          </h1>
          <p style={{ margin: "6px 0 0", color: "var(--muted)", fontSize: 13 }}>
            {centre?.name ?? "Centre"} — induction completion and certificate
            expiry for the selected certificate type (matched by stable code).
          </p>
        </div>
        <Can permission="reports.compliance.export">
          <button
            className="btn"
            disabled={exporting || isLoading}
            onClick={() => void onExport()}
          >
            <Icon name="download" /> {exporting ? "Exporting…" : "Export CSV"}
          </button>
        </Can>
      </div>

      <div
        className="row"
        style={{ gap: 12, flexWrap: "wrap", marginBottom: 16 }}
      >
        <Field label="Certificate type">
          <select
            style={{ ...inputStyle, minWidth: 220 }}
            value={resolvedCertificateCode}
            onChange={(e) => setCertificateCode(e.target.value)}
            disabled={codedCertTypes.length === 0}
          >
            {codedCertTypes.length === 0 ? (
              <option value={resolvedCertificateCode}>
                No coded certificate types
              </option>
            ) : (
              codedCertTypes.map((t) => (
                <option key={t.id} value={t.code ?? ""}>
                  {t.name}
                  {t.code ? ` (${t.code})` : ""}
                </option>
              ))
            )}
          </select>
        </Field>
        <Field label="Lead days">
          <input
            type="number"
            min={0}
            max={365}
            style={{ ...inputStyle, width: 100 }}
            value={leadDays}
            onChange={(e) => setLeadDays(Number(e.target.value) || 0)}
          />
        </Field>
        <Field label="Induction status">
          <select
            style={inputStyle}
            value={inductionStatus}
            onChange={(e) => setInductionStatus(e.target.value)}
          >
            {INDUCTION_STATUSES.map((s) => (
              <option key={s || "all"} value={s}>
                {s || "All"}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Certificate status">
          <select
            style={inputStyle}
            value={certificateStatus}
            onChange={(e) => setCertificateStatus(e.target.value)}
          >
            {CERT_STATUSES.map((s) => (
              <option key={s || "all"} value={s}>
                {s || "All"}
              </option>
            ))}
          </select>
        </Field>
        <button className="btn btn-ghost" onClick={() => void refetch()}>
          Refresh
        </button>
      </div>

      {summary && (
        <div
          className="row"
          style={{ gap: 12, flexWrap: "wrap", marginBottom: 20 }}
        >
          <SummaryChip
            label="Induction incomplete"
            value={summary.induction_incomplete}
            danger
          />
          <SummaryChip
            label={`${certificateLabel} expired`}
            value={summary.certificate_expired}
            danger
          />
          <SummaryChip
            label={`${certificateLabel} expiring`}
            value={summary.certificate_expiring}
            warn
          />
          <SummaryChip
            label={`${certificateLabel} missing`}
            value={summary.certificate_missing}
            danger
          />
          <SummaryChip
            label={`${certificateLabel} valid`}
            value={summary.certificate_valid}
          />
        </div>
      )}

      {isError && (
        <p style={{ color: "var(--discont)" }}>Could not load report.</p>
      )}
      {isLoading && <p style={{ color: "var(--muted)" }}>Loading…</p>}

      <h2 style={{ fontSize: 15, margin: "8px 0 10px" }}>Induction</h2>
      <div className="card" style={{ overflow: "auto", marginBottom: 24 }}>
        <table className="table" style={{ width: "100%", fontSize: 13 }}>
          <thead>
            <tr>
              <th>Name</th>
              <th>Legacy ID</th>
              <th>Status</th>
              <th>Completed on</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {inductionRows.map((r) => (
              <tr key={`ind-${r.sevadar_id}`}>
                <td>
                  {[r.first_name, r.last_name].filter(Boolean).join(" ") || "—"}
                </td>
                <td>{r.legacy_sevadar_id ?? "—"}</td>
                <td style={tone(r.status)}>{r.status}</td>
                <td>
                  {r.induction_completed_at
                    ? (formatDisplayDate(r.induction_completed_at) ?? "—")
                    : "—"}
                </td>
                <td>
                  <Link
                    className="btn btn-ghost btn-sm"
                    href={`/sevadars/${r.sevadar_id}`}
                  >
                    Open
                  </Link>
                </td>
              </tr>
            ))}
            {!isLoading && inductionRows.length === 0 && (
              <tr>
                <td colSpan={5} style={{ color: "var(--muted)" }}>
                  No induction rows for this filter.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <h2 style={{ fontSize: 15, margin: "8px 0 10px" }}>
        Certificates ({summary?.certificate_code ?? resolvedCertificateCode})
      </h2>
      <div className="card" style={{ overflow: "auto" }}>
        <table className="table" style={{ width: "100%", fontSize: 13 }}>
          <thead>
            <tr>
              <th>Name</th>
              <th>Legacy ID</th>
              <th>Status</th>
              <th>Expiry</th>
              <th>Days</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {certificateRows.map((r) => (
              <tr key={`cert-${r.sevadar_id}`}>
                <td>
                  {[r.first_name, r.last_name].filter(Boolean).join(" ") || "—"}
                </td>
                <td>{r.legacy_sevadar_id ?? "—"}</td>
                <td style={tone(r.status)}>{r.status}</td>
                <td>
                  {r.expiry_date
                    ? (formatDisplayDate(r.expiry_date) ?? "—")
                    : "—"}
                </td>
                <td>
                  {r.days_until_expiry != null ? r.days_until_expiry : "—"}
                </td>
                <td>
                  <Link
                    className="btn btn-ghost btn-sm"
                    href={`/sevadars/${r.sevadar_id}`}
                  >
                    Open
                  </Link>
                </td>
              </tr>
            ))}
            {!isLoading && certificateRows.length === 0 && (
              <tr>
                <td colSpan={6} style={{ color: "var(--muted)" }}>
                  No certificate rows for this filter.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function SummaryChip({
  label,
  value,
  danger,
  warn,
}: {
  label: string;
  value: number;
  danger?: boolean;
  warn?: boolean;
}) {
  return (
    <div
      style={{
        padding: "10px 14px",
        borderRadius: 10,
        border: "1px solid var(--line)",
        background: "var(--surface-2)",
        minWidth: 120,
      }}
    >
      <div style={{ fontSize: 11, color: "var(--muted)", marginBottom: 4 }}>
        {label}
      </div>
      <div
        style={{
          fontSize: 20,
          fontWeight: 700,
          color: danger
            ? "var(--discont)"
            : warn
              ? "var(--warn)"
              : "var(--ink)",
        }}
      >
        {value}
      </div>
    </div>
  );
}
