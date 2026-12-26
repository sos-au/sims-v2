"use client";

/**
 * Certificate Compliance Report — Spec 10. Standalone report, split from the
 * old combined compliance report; no relationship to the Induction
 * Compliance Report (/reports/induction). Rows link to the sevadar's Certs
 * & Languages tab.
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

const CERTS_TAB = "Certs & Languages";

const CERT_STATUSES = [
  { value: "", label: "All statuses" },
  { value: "EXPIRED", label: "Expired" },
  { value: "EXPIRING", label: "Expiring" },
  { value: "VALID", label: "Valid" },
  { value: "MISSING", label: "Missing" },
  { value: "NONE", label: "None" },
] as const;

function statusBadgeKind(status: string): BadgeKind {
  if (status === "EXPIRED" || status === "MISSING") return "danger";
  if (status === "EXPIRING") return "warn";
  if (status === "VALID") return "ok";
  return "gray";
}

export default function CertificateReportPage() {
  const router = useRouter();
  const { centre, centreId, isAllCentres } = useCentre();
  const { can, isLoading: meLoading } = useCurrentUser();
  const canRead = can("reports.certificate.read");

  const [search, setSearch] = React.useState("");
  const [certificateTypeId, setCertificateTypeId] = React.useState("");
  const [certificateStatus, setCertificateStatus] = React.useState("");
  const [leadDays, setLeadDays] = React.useState(30);
  const [exporting, setExporting] = React.useState(false);

  const { data: certTypes = [] } = useCertificateTypes(
    centreId,
    false,
    isAllCentres,
  );
  const activeCertTypes = React.useMemo(
    () => certTypes.filter((t) => t.is_active),
    [certTypes],
  );
  const resolvedCertificateTypeId = React.useMemo(() => {
    if (activeCertTypes.some((t) => t.id === certificateTypeId)) {
      return certificateTypeId;
    }
    return (
      activeCertTypes.find((t) => t.show_on_report)?.id ??
      activeCertTypes[0]?.id ??
      ""
    );
  }, [activeCertTypes, certificateTypeId]);

  const filters = {
    centreId,
    allCentres: isAllCentres,
    certificateTypeId: resolvedCertificateTypeId,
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
      feedback.success("Certificate compliance CSV downloaded");
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: "Could not export certificate report",
        description: "Check export permission or MFA, then try again.",
      });
    } finally {
      setExporting(false);
    }
  }

  function clearAllFilters() {
    setSearch("");
    setCertificateTypeId("");
    setCertificateStatus("");
    setLeadDays(30);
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
            style={{ gap: 6, fontSize: 12.5 }}
          >
            <Icon name="chevLeft" style={{ width: 14, height: 14 }} /> Reports
          </Link>
          <h1 className="title" style={{ marginTop: 8 }}>
            Certificate Compliance Report
          </h1>
          <p className="subtitle">
            {centre?.name ?? "Centre"} — certificate expiry for the selected
            certificate type.
          </p>
        </div>
        <Can permission="reports.certificate.export" centreId={centreId}>
          <SimsActionButton
            type="button"
            className="btn btn-ghost"
            disabled={exporting || isLoading || !resolvedCertificateTypeId}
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
            aria-label="Certificate type"
            value={resolvedCertificateTypeId}
            onChange={(e) => setCertificateTypeId(e.target.value)}
            disabled={activeCertTypes.length === 0}
          >
            {activeCertTypes.length === 0 ? (
              <option value="">No certificate types configured</option>
            ) : (
              activeCertTypes.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))
            )}
          </select>
          <select
            className="toolbar-select"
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
                    <td className="faint">{r.phone || "—"}</td>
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
          </SimsRecordsTable>
        </SimsSurface>
      )}
    </div>
  );
}
