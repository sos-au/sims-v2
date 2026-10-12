"use client";

/**
 * Certificate Compliance Report API (Spec 10). Standalone — split from the
 * combined compliance report; no relationship to the Induction Compliance
 * Report (see induction-report-api.ts).
 */
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  CertificateReportResponse,
  CertificateReportSummary,
} from "@/lib/api-types";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { centreScopeEnabled } from "@/lib/centre-scope";
import { queryKeys } from "@/lib/query-keys";

export type { CertificateReportResponse, CertificateReportSummary };

export interface CertificateReportFilters {
  centreId: string | null;
  allCentres?: boolean;
  certificateTypeId: string;
  leadDays?: number;
  certificateStatus?: string | null;
}

function filterParams(p: CertificateReportFilters) {
  return {
    ...(p.centreId ? { centre_id: p.centreId } : {}),
    certificate_type_id: p.certificateTypeId,
    lead_days: p.leadDays ?? 30,
    ...(p.certificateStatus ? { certificate_status: p.certificateStatus } : {}),
  };
}

export function useCertificateReport(
  p: CertificateReportFilters,
  enabled = true,
) {
  return useQuery({
    queryKey: queryKeys.certificateReport(
      p.centreId,
      p.certificateTypeId ?? "",
      p.leadDays ?? 30,
      p.certificateStatus ?? "",
    ),
    enabled:
      enabled &&
      centreScopeEnabled(p.centreId, p.allCentres ?? false) &&
      !!p.certificateTypeId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<CertificateReportResponse>(
        "/api/v1/reports/certificates",
        { params: filterParams(p) },
      );
      return data;
    },
  });
}

export async function downloadCertificateReportCsv(
  p: CertificateReportFilters,
): Promise<void> {
  await withTotpStepUp(async () => {
    const res = await api.get("/api/v1/reports/certificates/export", {
      params: filterParams(p),
      responseType: "blob",
    });
    const cd: string = res.headers["content-disposition"] ?? "";
    const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
    const filename = match?.[1] ?? "certificate-compliance-report.csv";
    const url = URL.createObjectURL(res.data);
    const a = document.createElement("a");
    a.href = url;
    a.download = decodeURIComponent(filename);
    a.click();
    URL.revokeObjectURL(url);
  });
}
