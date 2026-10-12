"use client";

/**
 * Induction Compliance Report API (Spec 10). Standalone — split from the
 * combined compliance report; no relationship to the Certificate Compliance
 * Report (see certificate-report-api.ts).
 */
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  InductionReportResponse,
  InductionReportSummary,
} from "@/lib/api-types";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { centreScopeEnabled } from "@/lib/centre-scope";
import { queryKeys } from "@/lib/query-keys";

export type { InductionReportResponse, InductionReportSummary };

export interface InductionReportFilters {
  centreId: string | null;
  allCentres?: boolean;
  inductionStatus?: string | null;
}

function filterParams(p: InductionReportFilters) {
  return {
    ...(p.centreId ? { centre_id: p.centreId } : {}),
    ...(p.inductionStatus ? { induction_status: p.inductionStatus } : {}),
  };
}

export function useInductionReport(p: InductionReportFilters, enabled = true) {
  return useQuery({
    queryKey: queryKeys.inductionReport(p.centreId, p.inductionStatus ?? ""),
    enabled: enabled && centreScopeEnabled(p.centreId, p.allCentres ?? false),
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<InductionReportResponse>(
        "/api/v1/reports/induction",
        { params: filterParams(p) },
      );
      return data;
    },
  });
}

export async function downloadInductionReportCsv(
  p: InductionReportFilters,
): Promise<void> {
  await withTotpStepUp(async () => {
    const res = await api.get("/api/v1/reports/induction/export", {
      params: filterParams(p),
      responseType: "blob",
    });
    const cd: string = res.headers["content-disposition"] ?? "";
    const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
    const filename = match?.[1] ?? "induction-compliance-report.csv";
    const url = URL.createObjectURL(res.data);
    const a = document.createElement("a");
    a.href = url;
    a.download = decodeURIComponent(filename);
    a.click();
    URL.revokeObjectURL(url);
  });
}
