"use client";

/**
 * Audit log data layer.
 *  - GET /audit-log — bounded explorer
 *  - GET /audit-log/export — redacted CSV/JSON evidence
 */
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import type { AuditFilterOptions, AuditLogListResponse } from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

export interface AuditLogParams {
  centreId?: string | null;
  entityType?: string;
  entityReference?: string;
  eventClass?: string;
  action?: string;
  source?: string;
  correlationId?: string;
  limit?: number;
  offset?: number;
  snapshotAt?: string;
  enabled?: boolean;
}

function toQueryParams(params: AuditLogParams) {
  return {
    centre_id: params.centreId || undefined,
    entity_type: params.entityType || undefined,
    entity_reference: params.entityReference || undefined,
    event_class: params.eventClass || undefined,
    action: params.action || undefined,
    source: params.source || undefined,
    correlation_id: params.correlationId || undefined,
    limit: params.limit,
    offset: params.offset,
    snapshot_at: params.snapshotAt,
  };
}

export function useAuditLog(params: AuditLogParams) {
  const {
    centreId,
    entityType,
    entityReference,
    eventClass,
    action,
    source,
    correlationId,
    limit = 100,
    offset = 0,
    snapshotAt,
    enabled = true,
  } = params;
  return useQuery({
    queryKey: queryKeys.auditLog(
      centreId ?? "",
      entityType ?? "",
      entityReference ?? "",
      eventClass ?? "",
      action ?? "",
      source ?? "",
      correlationId ?? "",
      limit,
      offset,
      snapshotAt ?? "",
    ),
    enabled,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<AuditLogListResponse>(
        "/api/v1/audit-log",
        {
          params: toQueryParams({
            centreId,
            entityType,
            entityReference,
            eventClass,
            action,
            source,
            correlationId,
            limit,
            offset,
            snapshotAt,
          }),
        },
      );
      return data;
    },
  });
}

export async function downloadAuditExport(
  params: AuditLogParams & { format: "csv" | "json" },
): Promise<void> {
  const response = await api.get("/api/v1/audit-log/export", {
    params: {
      ...toQueryParams(params),
      format: params.format,
      limit: params.limit ?? 500,
    },
    responseType: "blob",
  });
  const disposition = response.headers["content-disposition"] as
    string | undefined;
  const match = disposition?.match(/filename="([^"]+)"/);
  const filename =
    match?.[1] ?? `audit_evidence.${params.format === "json" ? "json" : "csv"}`;
  const blob = new Blob([response.data], {
    type: String(
      response.headers["content-type"] || "application/octet-stream",
    ),
  });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export function useAuditFilterOptions(enabled = true) {
  return useQuery({
    queryKey: ["audit-log", "filter-options"] as const,
    enabled,
    staleTime: CACHE_POLICY.reference,
    queryFn: async () => {
      const { data } = await api.get<AuditFilterOptions>(
        "/api/v1/audit-log/filter-options",
      );
      return data;
    },
  });
}
