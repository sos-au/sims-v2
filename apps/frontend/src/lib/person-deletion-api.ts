"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import api from "@/lib/api";

export type DeletionBlocker = { code: string; message: string; details: Record<string, unknown>[] };
export type DeletionGroup = { key: string; count: number; details: Record<string, unknown>[] };
export type PersonDeletionPreflight = {
  subject_type: "SANGAT" | "SEVADAR";
  subject_id: string;
  centre_id: string | null;
  groups: DeletionGroup[];
  blockers: DeletionBlocker[];
  required_confirmations: string[];
  review_request_id: string | null;
};
export type PersonDeletionRequest = {
  confirmed: boolean;
  confirmations: string[];
  physical_card_returned?: boolean | null;
  reason_code?: string | null;
};
export type PersonDeletionResponse = {
  operation_id: string;
  status: string;
  preflight: PersonDeletionPreflight;
};

export async function getPersonDeletionPreflight(type: "SANGAT" | "SEVADAR", id: string) {
  const resource = type === "SANGAT" ? "sangat" : "sevadar";
  const { data } = await api.get<PersonDeletionPreflight>(`/api/v1/person-deletion/${resource}/${id}`);
  return data;
}

export async function deletePerson(type: "SANGAT" | "SEVADAR", id: string, request: PersonDeletionRequest) {
  const resource = type === "SANGAT" ? "sangat" : "sevadar";
  const { data } = await api.post<PersonDeletionResponse>(`/api/v1/person-deletion/${resource}/${id}`, request);
  return data;
}

export async function retryPersonDeletion(operationId: string) {
  await api.post(`/api/v1/person-deletion/operations/${operationId}/retry`);
}

export function usePersonDeletionPreflight(type: "SANGAT" | "SEVADAR", id: string, enabled = true) {
  return useQuery({
    queryKey: ["person-deletion", type, id],
    queryFn: () => getPersonDeletionPreflight(type, id),
    enabled,
  });
}

export function useDeletePerson() {
  return useMutation({ mutationFn: ({ type, id, request }: { type: "SANGAT" | "SEVADAR"; id: string; request: PersonDeletionRequest }) => deletePerson(type, id, request) });
}

export function useRetryPersonDeletion() {
  return useMutation({ mutationFn: retryPersonDeletion });
}
