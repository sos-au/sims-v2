"use client";

/**
 * Induction + certificate compliance report — centre-scoped overdue/expiring view + CSV.
 */
import * as React from "react";
import Link from "next/link";
import { toast } from "sonner";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { Badge, Field, Stat, inputStyle } from "@/components/primitives";
import type { BadgeKind } from "@/components/primitives";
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

function statusBadgeKind(status: string): BadgeKind {
  if (status === "EXPIRED" || status === "INCOMPLETE" || status === "MISSING") {
    return "danger";
  }
  if (status === "EXPIRING" || status === "COMPLETE_NO_DATE") return "warn";
  if (status === "VALID" || status === "COMPLETE") return "ok";
  return "gray";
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
    return <div className="page fade-in empty">Loading…</div>;
  }

  if (!canRead) {
    return (
      <div className="page fade-in">
        <h1 className="title">Compliance report</h1>
        <p className="subtitle">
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
            Induction &amp; certificate compliance
          </h1>
          <p className="subtitle">
            {centre?.name ?? "Centre"} — induction completion and certificate
            expiry for the selected certificate type (matched by stable code).
          </p>
        </div>
        <Can permission="reports.compliance.export">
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
          gap: 12,
          alignItems: "center",
          flexWrap: "wrap",
          marginBottom: 16,
        }}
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
        <button
          type="button"
          className="btn btn-ghost"
          style={{ marginLeft: "auto" }}
          onClick={() => void refetch()}
        >
          Refresh
        </button>
      </div>

      {summary && (
        <div
          className="row"
          style={{ gap: 12, flexWrap: "wrap", marginBottom: 20 }}
        >
          <Stat
            label="Induction incomplete"
            value={summary.induction_incomplete}
            accent="var(--danger)"
          />
          <Stat
            label={`${certificateLabel} expired`}
            value={summary.certificate_expired}
            accent="var(--danger)"
          />
          <Stat
            label={`${certificateLabel} expiring`}
            value={summary.certificate_expiring}
            accent="var(--warn)"
          />
          <Stat
            label={`${certificateLabel} missing`}
            value={summary.certificate_missing}
            accent="var(--danger)"
          />
          <Stat
            label={`${certificateLabel} valid`}
            value={summary.certificate_valid}
          />
        </div>
      )}

      {isError && (
        <div className="empty card card-pad" style={{ marginBottom: 16 }}>
          Could not load report.
        </div>
      )}
      {isLoading && <div className="empty card card-pad">Loading…</div>}

      <h2 className="sec" style={{ margin: "8px 0 10px" }}>
        Induction
      </h2>
      <div className="card" style={{ overflow: "auto", marginBottom: 24 }}>
        <table className="tbl">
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
              <tr key={`ind-${r.sevadar_id}`} style={{ cursor: "default" }}>
                <td>
                  {[r.first_name, r.last_name].filter(Boolean).join(" ") || "—"}
                </td>
                <td>{r.legacy_sevadar_id ?? "—"}</td>
                <td>
                  <Badge kind={statusBadgeKind(r.status)}>{r.status}</Badge>
                </td>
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
              <tr style={{ cursor: "default" }}>
                <td colSpan={5} className="faint">
                  No induction rows for this filter.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <h2 className="sec" style={{ margin: "8px 0 10px" }}>
        Certificates ({summary?.certificate_code ?? resolvedCertificateCode})
      </h2>
      <div className="card" style={{ overflow: "auto" }}>
        <table className="tbl">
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
              <tr key={`cert-${r.sevadar_id}`} style={{ cursor: "default" }}>
                <td>
                  {[r.first_name, r.last_name].filter(Boolean).join(" ") || "—"}
                </td>
                <td>{r.legacy_sevadar_id ?? "—"}</td>
                <td>
                  <Badge kind={statusBadgeKind(r.status)}>{r.status}</Badge>
                </td>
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
              <tr style={{ cursor: "default" }}>
                <td colSpan={6} className="faint">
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
