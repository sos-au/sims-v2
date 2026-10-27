"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import { queryKeys } from "@/lib/query-keys";
import { withTotpStepUp } from "@/lib/with-totp-step-up";

export type PhoneTreeSourceFilters = {
  search?: string;
  filter?: "all" | "sevadars" | "non_sevadars";
  gender?: string;
  status?: string;
  suburb?: string;
  on_waitlist?: boolean;
  contactable?: boolean;
  one_per_family?: boolean;
};

export type PhoneTreeTeamInput = {
  name: string;
  team_leader_name: string;
  callers: { name: string }[];
};

export type PhoneTreeCreate = {
  centre_id: string;
  name: string;
  sangat_ids: string[];
  source_filters: PhoneTreeSourceFilters;
  teams: PhoneTreeTeamInput[];
};

export type PhoneTreeCampaignListItem = {
  id: string;
  centre_id: string;
  name: string;
  status: string;
  participant_count: number;
  completed_count: number;
  caller_count: number;
  created_at: string;
  generated_at?: string | null;
};

export type PhoneTreeCaller = {
  id: string;
  name: string;
  file_name: string;
  position: number;
  assigned_count: number;
  completed_count: number;
};

export type PhoneTreeTeam = {
  id: string;
  name: string;
  team_leader_name: string;
  position: number;
  assigned_count: number;
  completed_count: number;
  callers: PhoneTreeCaller[];
};

export type PhoneTreeAssignment = {
  id: string;
  list_order: number;
  first_name?: string | null;
  last_name?: string | null;
  mobile?: string | null;
  suburb?: string | null;
  team_name: string;
  team_leader_name: string;
  caller_name: string;
  caller_file_name: string;
  phone_call_status?: string | null;
  management_response_required?: boolean | null;
  language_callback_required?: boolean | null;
  additional_comments?: string | null;
};

export type PhoneTreeCampaign = {
  id: string;
  centre_id: string;
  name: string;
  status: string;
  source_filters: PhoneTreeSourceFilters;
  participant_count: number;
  completed_count: number;
  outstanding_count: number;
  management_response_count: number;
  language_callback_count: number;
  outcome_counts: Record<string, number>;
  created_at: string;
  generated_at?: string | null;
  teams: PhoneTreeTeam[];
};

export type PhoneTreeAssignmentList = {
  total: number;
  items: PhoneTreeAssignment[];
};

export type PhoneTreeUploadResult = {
  imported_rows: number;
  rejected_rows: number;
  files: {
    filename: string;
    imported_rows: number;
    rejected_rows: number;
    error?: string | null;
  }[];
};

export function usePhoneTreeCampaigns(centreId: string | null) {
  return useQuery({
    queryKey: queryKeys.phoneTree.campaigns(centreId),
    enabled: Boolean(centreId),
    queryFn: async () => {
      const { data } = await api.get<PhoneTreeCampaignListItem[]>(
        "/api/v1/phone-tree/campaigns",
        { params: { centre_id: centreId } },
      );
      return data;
    },
  });
}

export function usePhoneTreeCampaign(campaignId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.phoneTree.campaign(campaignId),
    enabled: Boolean(campaignId),
    queryFn: async () => {
      const { data } = await api.get<PhoneTreeCampaign>(
        `/api/v1/phone-tree/campaigns/${campaignId}`,
      );
      return data;
    },
  });
}

export function usePhoneTreeAssignments(params: {
  campaignId: string;
  search?: string;
  offset?: number;
  limit?: number;
  enabled?: boolean;
}) {
  const {
    campaignId,
    search = "",
    offset = 0,
    limit = 50,
    enabled = true,
  } = params;
  return useQuery({
    queryKey: queryKeys.phoneTree.assignments(
      campaignId,
      search,
      offset,
      limit,
    ),
    enabled: Boolean(campaignId) && enabled,
    placeholderData: (previous) => previous,
    queryFn: async () => {
      const { data } = await api.get<PhoneTreeAssignmentList>(
        `/api/v1/phone-tree/campaigns/${campaignId}/assignments`,
        { params: { search: search || undefined, offset, limit } },
      );
      return data;
    },
  });
}

export function useCreatePhoneTree() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: PhoneTreeCreate) => {
      const { data } = await api.post<PhoneTreeCampaign>(
        "/api/v1/phone-tree/campaigns",
        body,
      );
      return data;
    },
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.phoneTree.all });
      queryClient.setQueryData(queryKeys.phoneTree.campaign(data.id), data);
    },
  });
}

export function useDeletePhoneTree() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (campaignId: string) => {
      await api.delete(`/api/v1/phone-tree/campaigns/${campaignId}`);
      return campaignId;
    },
    onSuccess: (campaignId) => {
      queryClient.removeQueries({
        queryKey: queryKeys.phoneTree.campaign(campaignId),
      });
      queryClient.invalidateQueries({ queryKey: queryKeys.phoneTree.all });
    },
  });
}

export async function downloadPhoneTree(campaign: PhoneTreeCampaign) {
  const response = await withTotpStepUp(() =>
    api.post(
      `/api/v1/phone-tree/campaigns/${campaign.id}/generate`,
      undefined,
      { responseType: "blob" },
    ),
  );
  const blob = new Blob([response.data], { type: "application/zip" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `phone_tree_${campaign.name.replace(/[^a-z0-9]+/gi, "_")}.zip`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export function useUploadPhoneTree(campaignId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (files: File[]) => {
      const form = new FormData();
      files.forEach((file) => form.append("files", file));
      const { data } = await withTotpStepUp(() =>
        api.post<PhoneTreeUploadResult>(
          `/api/v1/phone-tree/campaigns/${campaignId}/uploads`,
          form,
          { headers: { "Content-Type": "multipart/form-data" } },
        ),
      );
      return data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: queryKeys.phoneTree.campaign(campaignId),
      });
      queryClient.invalidateQueries({ queryKey: queryKeys.phoneTree.all });
    },
  });
}
