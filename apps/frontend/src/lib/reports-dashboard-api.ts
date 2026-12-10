"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export type ChartType = "table" | "bar" | "pie" | "line";

export interface QueryUsage {
  dashboard_id: string;
  dashboard_name: string;
  chart_type: string;
}

export interface SavedQuery {
  id: string;
  name: string;
  description: string | null;
  sql: string;
  created_by: string | null;
  created_by_name: string | null;
  updated_by: string | null;
  updated_by_name: string | null;
  created_at: string;
  updated_at: string;
  used_on: QueryUsage[];
}

export interface Dashboard {
  id: string;
  name: string;
  description: string | null;
  created_by: string | null;
  created_by_name: string | null;
  created_at: string;
  card_count: number;
  card_names: string[];
}

export interface DashboardCard {
  id: string;
  dashboard_id: string;
  tab_id: string;
  saved_query_id: string;
  position: number;
  chart_type: ChartType;
  chart_config: string | null;
  saved_query?: SavedQuery;
}

export interface DashboardTab {
  id: string;
  dashboard_id: string;
  name: string;
  position: number;
  cards: DashboardCard[];
}

export interface DashboardWithCards extends Dashboard {
  cards: DashboardCard[];
  tabs: DashboardTab[];
}

export interface SchemaTable {
  name: string;
  columns: string[];
}

export interface QueryRunResult {
  columns: string[];
  rows: unknown[][];
  row_count: number;
  truncated: boolean;
}

// ---------------------------------------------------------------------------
// Saved Queries
// ---------------------------------------------------------------------------

export function useSavedQueries(enabled = true) {
  return useQuery({
    enabled,
    queryKey: queryKeys.reportsDashboard.queries,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<SavedQuery[]>(
        "/api/v1/reports/dashboard/queries",
      );
      return data;
    },
  });
}

export function useSavedQuery(id: string | undefined) {
  return useQuery({
    queryKey: queryKeys.reportsDashboard.query(id),
    enabled: !!id,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<SavedQuery>(
        `/api/v1/reports/dashboard/queries/${id}`,
      );
      return data;
    },
  });
}

export function useCreateSavedQuery() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: {
      name: string;
      description?: string;
      sql: string;
    }) => {
      const { data } = await api.post<SavedQuery>(
        "/api/v1/reports/dashboard/queries",
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.reportsDashboard.queries });
    },
  });
}

export function useUpdateSavedQuery(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: {
      name?: string;
      description?: string;
      sql?: string;
    }) => {
      const { data } = await api.put<SavedQuery>(
        `/api/v1/reports/dashboard/queries/${id}`,
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.reportsDashboard.queries });
      qc.invalidateQueries({ queryKey: queryKeys.reportsDashboard.query(id) });
    },
  });
}

export function useDeleteSavedQuery() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) => {
      await api.delete(`/api/v1/reports/dashboard/queries/${id}`);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.reportsDashboard.queries });
      qc.invalidateQueries({ queryKey: queryKeys.reportsDashboard.dashboards });
      qc.invalidateQueries({ queryKey: ["reports-dashboard"] });
    },
  });
}

export function useRunSavedQuery() {
  return useMutation({
    mutationFn: async (id: string) => {
      const { data } = await api.post<QueryRunResult>(
        `/api/v1/reports/dashboard/queries/${id}/run`,
      );
      return data;
    },
  });
}

/** Download a custom report's results as CSV (needs reports.custom_report.export). */
export async function downloadCustomReportCsv(id: string): Promise<void> {
  const response = await api.get<Blob>(
    `/api/v1/reports/dashboard/queries/${id}/export`,
    { responseType: "blob" },
  );
  const disposition = String(response.headers["content-disposition"] ?? "");
  const match = /filename="?([^";]+)"?/i.exec(disposition);
  const url = window.URL.createObjectURL(response.data);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = match?.[1] ?? "custom-report.csv";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.URL.revokeObjectURL(url);
}

export function useRunAdhocQuery() {
  return useMutation({
    mutationFn: async (sql: string) => {
      const { data } = await api.post<QueryRunResult>(
        "/api/v1/reports/dashboard/queries/run",
        {
          name: "_adhoc",
          sql,
        },
      );
      return data;
    },
  });
}

export function useSchemaTables() {
  return useQuery({
    queryKey: queryKeys.reportsDashboard.schema,
    staleTime: CACHE_POLICY.staticReference,
    queryFn: async () => {
      const { data } = await api.get<SchemaTable[]>(
        "/api/v1/reports/dashboard/schema",
      );
      return data;
    },
  });
}

// ---------------------------------------------------------------------------
// Dashboards
// ---------------------------------------------------------------------------

export function useDashboards(enabled = true) {
  return useQuery({
    enabled,
    queryKey: queryKeys.reportsDashboard.dashboards,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<Dashboard[]>(
        "/api/v1/reports/dashboard/dashboards",
      );
      return data;
    },
  });
}

export function useDashboard(id: string | undefined) {
  return useQuery({
    queryKey: queryKeys.reportsDashboard.dashboard(id),
    enabled: !!id,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<DashboardWithCards>(
        `/api/v1/reports/dashboard/dashboards/${id}`,
      );
      return data;
    },
  });
}

export function useCreateDashboard() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { name: string; description?: string }) => {
      const { data } = await api.post<Dashboard>(
        "/api/v1/reports/dashboard/dashboards",
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.reportsDashboard.dashboards });
    },
  });
}

export function useUpdateDashboard(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { name?: string; description?: string }) => {
      const { data } = await api.put<Dashboard>(
        `/api/v1/reports/dashboard/dashboards/${id}`,
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.reportsDashboard.dashboards });
      qc.invalidateQueries({
        queryKey: queryKeys.reportsDashboard.dashboard(id),
      });
    },
  });
}

export function useDeleteDashboard() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) => {
      await api.delete(`/api/v1/reports/dashboard/dashboards/${id}`);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.reportsDashboard.dashboards });
      qc.invalidateQueries({ queryKey: queryKeys.reportsDashboard.queries });
    },
  });
}

export function useAddCard(dashboardId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: {
      saved_query_id: string;
      position?: number;
      chart_type?: string;
      chart_config?: string;
      tab_id?: string;
      tab_name?: string;
    }) => {
      const { data } = await api.post<DashboardCard>(
        `/api/v1/reports/dashboard/dashboards/${dashboardId}/cards`,
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: queryKeys.reportsDashboard.dashboard(dashboardId),
      });
    },
  });
}

export function useUpdateCard(dashboardId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (params: {
      cardId: string;
      body: {
        position?: number;
        chart_type?: string;
        chart_config?: string;
        tab_id?: string;
      };
    }) => {
      const { data } = await api.put<DashboardCard>(
        `/api/v1/reports/dashboard/dashboards/${dashboardId}/cards/${params.cardId}`,
        params.body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: queryKeys.reportsDashboard.dashboard(dashboardId),
      });
    },
  });
}

export function useRemoveCard(dashboardId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (cardId: string) => {
      await api.delete(
        `/api/v1/reports/dashboard/dashboards/${dashboardId}/cards/${cardId}`,
      );
    },
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: queryKeys.reportsDashboard.dashboard(dashboardId),
      });
    },
  });
}

// ---------------------------------------------------------------------------
// Dashboard Tabs
// ---------------------------------------------------------------------------

export function useCreateTab(dashboardId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { name: string }) => {
      const { data } = await api.post<DashboardTab>(
        `/api/v1/reports/dashboard/dashboards/${dashboardId}/tabs`,
        body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: queryKeys.reportsDashboard.dashboard(dashboardId),
      });
    },
  });
}

export function useUpdateTab(dashboardId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (params: {
      tabId: string;
      body: { name?: string; position?: number };
    }) => {
      const { data } = await api.patch<DashboardTab>(
        `/api/v1/reports/dashboard/dashboards/${dashboardId}/tabs/${params.tabId}`,
        params.body,
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: queryKeys.reportsDashboard.dashboard(dashboardId),
      });
    },
  });
}

export function useDeleteTab(dashboardId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (tabId: string) => {
      await api.delete(
        `/api/v1/reports/dashboard/dashboards/${dashboardId}/tabs/${tabId}`,
      );
    },
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: queryKeys.reportsDashboard.dashboard(dashboardId),
      });
      qc.invalidateQueries({ queryKey: queryKeys.reportsDashboard.dashboards });
      qc.invalidateQueries({ queryKey: queryKeys.reportsDashboard.queries });
    },
  });
}
