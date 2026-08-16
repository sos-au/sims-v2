"use client";

/**
 * Certificate Compliance Report — Spec 10. Standalone report, split from the
 * old combined compliance report; no relationship to the Induction
 * Compliance Report (/reports/induction). Rows link to the sevadar's Certs
 * & Languages tab.
 */
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { Can } from "@/components/can";
import { Icon } from "@/components/icon";
import { Avatar, Badge, Field, inputStyle } from "@/components/primitives";
import type { BadgeKind } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { useCertificateTypes } from "@/lib/certificate-types-api";
import {
  downloadCertificateReportCsv,
  useCertificateReport,
} from "@/lib/certificate-report-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { formatDisplayDate } from "@/lib/utils";

const DEFAULT_CERTIFICATE_CODE = "WWCC";
const CERTS_TAB = "Certs & Languages";

const CERT_STATUSES = [
  { value: "", label: "All statuses" },
  { value: "EXPIRED", label: "Expired" },
  { value: "EXPIRING", label: "Expiring" },
  { value: "VALID", label: "Valid" },
  { value: "MISSING", label: "Missing" },
  { value: "NONE", label: "None" },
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
  if (status === "EXPIRED" || status === "MISSING") return "danger";
  if (status === "EXPIRING") return "warn";
  if (status === "VALID") return "ok";
  return "gray";
}

export default function CertificateReportPage() {
  const router = useRouter();
  const { centre, centreId } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("reports.certificate.read");

  const [search, setSearch] = React.useState("");
  const [certificateCode, setCertificateCode] = React.useState(
    DEFAULT_CERTIFICATE_CODE,
  );
  const [certificateStatus, setCertificateStatus] = React.useState("");
  const [leadDays, setLeadDays] = React.useState(30);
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

  const filters = {
    centreId,
    certificateCode: resolvedCertificateCode,
    leadDays,
    certificateStatus: certificateStatus || null,
  };
  const { data, isLoading, isError, refetch } = useCertificateReport(
    filters,
    canRead,
  );

  async function onExport() {
    setExporting(true);
    try {
      await downloadCertificateReportCsv(filters);
      toast.success("Certificate compliance CSV downloaded");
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
          You need <code>reports.certificate.read</code> to view this report.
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
            Certificate compliance report
          </h1>
          <p className="subtitle">
            {centre?.name ?? "Centre"} — certificate expiry for the selected
            certificate type (matched by stable code).
          </p>
        </div>
        <Can permission="reports.certificate.export" centreId={centreId}>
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
            style={{ ...filterSelectStyle, flex: "0 0 220px" }}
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
          <select
            style={{ ...filterSelectStyle, flex: "0 0 160px" }}
            value={certificateStatus}
            onChange={(e) => setCertificateStatus(e.target.value)}
          >
            {CERT_STATUSES.map((s) => (
              <option key={s.value || "all"} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
          <Field label="Lead days">
            <input
              type="number"
              min={0}
              max={365}
              style={{ ...inputStyle, width: 90 }}
              value={leadDays}
              onChange={(e) => setLeadDays(Number(e.target.value) || 0)}
            />
          </Field>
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
                <th>Cert ID</th>
                <th>Cert type</th>
                <th>Expiry</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const name =
                  [r.first_name, r.last_name].filter(Boolean).join(" ") || "—";
                return (
                  <tr
                    key={r.sevadar_id}
                    onClick={() =>
                      router.push(
                        `/sevadars/${r.sevadar_id}?tab=${encodeURIComponent(CERTS_TAB)}`,
                      )
                    }
                  >
                    <td>
                      <div className="row" style={{ gap: 10 }}>
                        <Avatar name={name} size={26} />
                        <b style={{ color: "var(--indigo)" }}>{name}</b>
                      </div>
                    </td>
                    <td className="faint">{r.id_number ?? "—"}</td>
                    <td className="faint">{r.certificate_type_name ?? "—"}</td>
                    <td className="faint">
                      {r.expiry_date
                        ? (formatDisplayDate(r.expiry_date) ?? "—")
                        : "—"}
                    </td>
                    <td>
                      <Badge kind={statusBadgeKind(r.status)}>{r.status}</Badge>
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
