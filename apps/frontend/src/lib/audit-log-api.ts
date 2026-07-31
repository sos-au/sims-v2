"use client";

/**
 * Audit log data layer.
 *  - GET /audit-log?entity_type=&entity_id=&centre_id=&limit=&offset= -> { total, items }
 */
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";

export interface AuditLogEntry {
  id: string;
  entity_type: string;
  entity_id: string;
  action: string;
  event_class: string;
  source: string;
  schema_version: number;
  field: string | null;
  old_value: string | null;
  new_value: string | null;
  correlation_id: string | null;
  reason: string | null;
  subject_version: number | null;
  redaction_policy: string;
  centre_id: string | null;
  actor_name: string | null;
  created_at: string;
}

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
      const { data } = await api.get<{ total: number; items: AuditLogEntry[] }>(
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
