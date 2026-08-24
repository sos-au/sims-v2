"use client";

import { useQueries } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  IdentifierSearchResponse,
  IdentifierSearchResult,
} from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

export const SEARCH_ENTITY_TYPES = ["sangat", "sevadar"] as const;
export type SearchEntityType = (typeof SEARCH_ENTITY_TYPES)[number];

const SEARCH_LIMIT = 6;
const MAX_RESULTS = 8;

async function searchIdentifiers(
  centreId: string,
  term: string,
  entityType: SearchEntityType,
): Promise<IdentifierSearchResponse> {
  const { data } = await api.post<IdentifierSearchResponse>(
    "/api/v1/identifiers/search",
    {
      centre_id: centreId,
      entity_type: entityType,
      limit: SEARCH_LIMIT,
      term,
    },
  );
  return data;
}

export function useIdentifierSearch(
  centreId: string | null,
  term: string,
  entityTypes: readonly SearchEntityType[],
) {
  const cleanedTerm = term.trim();
  const enabled = Boolean(
    centreId && cleanedTerm.length >= 2 && entityTypes.length > 0,
  );
  const queries = useQueries({
    queries: entityTypes.map((entityType) => ({
      queryKey: queryKeys.identifierSearch(centreId, entityType, cleanedTerm),
      enabled,
      staleTime: CACHE_POLICY.operational,
      queryFn: () => {
        if (!centreId) {
          return Promise.resolve({ items: [], truncated: false });
        }
        return searchIdentifiers(centreId, cleanedTerm, entityType);
      },
    })),
  });

  const items = queries
    .flatMap((query) => (query.isError ? [] : (query.data?.items ?? [])))
    .filter((item): item is IdentifierSearchResult => !!item.entity_uuid)
    .slice(0, MAX_RESULTS);

  return {
    items,
    truncated: queries.some((query) => query.data?.truncated ?? false),
    isLoading: enabled && queries.some((query) => query.isPending),
    isError: enabled && queries.some((query) => query.isError),
  };
}
