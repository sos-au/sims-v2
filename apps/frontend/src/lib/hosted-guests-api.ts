"use client";

import api from "@/lib/api";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

export type GuestHandoffCertificate = {
  code: string;
  name: string;
  expiry_date?: string | null;
};

export type GuestHandoffPacket = {
  version: number;
  handoff_id: string;
  home_sevadar_id: string;
  home_centre_id: string;
  home_centre_code: string;
  home_centre_name: string;
  ops_centre_code: string;
  first_name?: string | null;
  last_name?: string | null;
  preferred_name?: string | null;
  title?: string | null;
  gender?: string | null;
  mobile?: string | null;
  email?: string | null;
  birth_year?: number | null;
  is_initiated?: boolean;
  year_initiated?: number | null;
  certificates?: GuestHandoffCertificate[];
  photo_content_type?: string | null;
  photo_filename?: string | null;
  photo_sha256?: string | null;
  photo_base64?: string | null;
  home_placement_id?: string | null;
  valid_from: string;
  valid_to?: string | null;
  reason?: string | null;
  payload_hash: string;
};

export type HostedGuestRecord = {
  id: string;
  local_sevadar_id: string;
  ops_centre_id: string;
  ops_centre_name?: string | null;
  home_sevadar_id: string;
  home_centre_code: string;
  home_centre_name: string;
  status: "ACTIVE" | "ENDED";
  valid_from: string;
  valid_to?: string | null;
  reason?: string | null;
  handoff_id: string;
  display_name?: string | null;
};

export function useHostedGuests(centreId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.hostedGuests(centreId ?? ""),
    enabled: !!centreId,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<{ items: HostedGuestRecord[] }>(
        "/api/v1/hosted-guests",
        { params: { centre_id: centreId } },
      );
      return data;
    },
  });
}

export function useImportHostedGuest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: {
      packet: GuestHandoffPacket;
      ops_centre_id?: string;
    }) => {
      const { data } = await api.post<HostedGuestRecord>(
        "/api/v1/hosted-guests/import",
        body,
      );
      return data;
    },
    onSuccess: (data) => {
      qc.invalidateQueries({
        queryKey: queryKeys.hostedGuests(data.ops_centre_id),
      });
      qc.invalidateQueries({ queryKey: queryKeys.sevadars.all });
    },
  });
}

export function useEndHostedGuest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (profileId: string) => {
      const { data } = await api.post<HostedGuestRecord>(
        `/api/v1/hosted-guests/${profileId}/end`,
      );
      return data;
    },
    onSuccess: (data) => {
      qc.invalidateQueries({
        queryKey: queryKeys.hostedGuests(data.ops_centre_id),
      });
    },
  });
}

export async function exportPlacementHandoff(
  sevadarId: string,
  placementId: string,
): Promise<{ packet: GuestHandoffPacket; filename: string }> {
  const { data } = await api.post<{
    packet: GuestHandoffPacket;
    filename: string;
  }>(`/api/v1/sevadars/${sevadarId}/placements/${placementId}/handoff`);
  return data;
}
