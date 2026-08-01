"use client";

/**
 * Audit log data layer.
 *  - GET /audit-log?entity_type=&entity_id=&centre_id=&limit=&offset= -> { total, items }
 */
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import type { AuditLogListResponse } from "@/lib/api-types";

export interface AuditLogParams {
  centreId?: string | null;
  entityType?: string;
  entityId?: string;
  limit?: number;
  offset?: number;
}

export function useAuditLog(params: AuditLogParams) {
  const { centreId, entityType, entityId, limit = 100, offset = 0 } = params;
  return useQuery({
    queryKey: [
      "audit-log",
      centreId ?? "",
      entityType ?? "",
      entityId ?? "",
      limit,
      offset,
    ],
    queryFn: async () => {
      const { data } = await api.get<AuditLogListResponse>(
        "/api/v1/audit-log",
        {
          params: {
            centre_id: centreId || undefined,
            entity_type: entityType || undefined,
            entity_id: entityId || undefined,
            limit,
            offset,
          },
        },
      );
      return data;
    },
  });
}
