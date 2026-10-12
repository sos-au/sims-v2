"use client";

/**
 * Induction + certificate compliance report API (Spec 10).
 */
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  ComplianceReportResponse,
  ComplianceReportSummary,
} from "@/lib/api-types";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { centreScopeEnabled } from "@/lib/centre-scope";
import { queryKeys } from "@/lib/query-keys";

export type { ComplianceReportResponse, ComplianceReportSummary };

export interface ComplianceFilters {
  centreId: string | null;
  allCentres?: boolean;
  certificateTypeId?: string;
  leadDays?: number;
  inductionStatus?: string | null;
  certificateStatus?: string | null;
}

function filterParams(p: ComplianceFilters) {
  return {
    ...(p.centreId ? { centre_id: p.centreId } : {}),
    ...(p.certificateTypeId
      ? { certificate_type_id: p.certificateTypeId }
      : {}),
    lead_days: p.leadDays ?? 30,
    ...(p.inductionStatus ? { induction_status: p.inductionStatus } : {}),
    ...(p.certificateStatus ? { certificate_status: p.certificateStatus } : {}),
  };
}

export function useComplianceReport(p: ComplianceFilters, enabled = true) {
  return useQuery({
    queryKey: queryKeys.compliance(
      p.centreId,
      p.certificateTypeId ?? "",
      p.leadDays ?? 30,
      p.inductionStatus ?? "",
      p.certificateStatus ?? "",
    ),
    enabled:
      enabled &&
      centreScopeEnabled(p.centreId, p.allCentres ?? false) &&
      !!p.certificateTypeId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<ComplianceReportResponse>(
        "/api/v1/reports/compliance",
        { params: filterParams(p) },
      );
      return data;
    },
  });
}
export function useComplianceSummary(
  centreId: string | null,
  certificateTypeId: string | null,
  enabled = true,
  allCentres = false,
) {
  return useQuery({
    queryKey: queryKeys.complianceSummary(centreId, certificateTypeId ?? ""),
    enabled:
      enabled &&
      centreScopeEnabled(centreId, allCentres) &&
      !!certificateTypeId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<ComplianceReportSummary>(
        "/api/v1/reports/compliance/summary",
        {
          params: {
            ...(centreId ? { centre_id: centreId } : {}),
            certificate_type_id: certificateTypeId,
          },
        },
      );
      return data;
    },
  });
}

export async function downloadComplianceCsv(
  p: ComplianceFilters,
): Promise<void> {
  await withTotpStepUp(async () => {
    const res = await api.get("/api/v1/reports/compliance/export", {
      params: filterParams(p),
      responseType: "blob",
    });
    const cd: string = res.headers["content-disposition"] ?? "";
    const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
    const filename = match?.[1] ?? "compliance-report.csv";
    const url = URL.createObjectURL(res.data);
    const a = document.createElement("a");
    a.href = url;
    a.download = decodeURIComponent(filename);
    a.click();
    URL.revokeObjectURL(url);
  });
}
