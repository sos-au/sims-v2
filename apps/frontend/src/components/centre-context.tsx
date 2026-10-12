"use client";

/**
 * Centre context — fetches centres from the API, defaults to this
 * installation's database centre (from GET /users/me), holds the selection in
 * React state, and exposes it to every screen as a scoping filter. Persisted
 * to localStorage.
 */
import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import type { Centre } from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { queryKeys } from "@/lib/query-keys";

interface CentreContextValue {
  centres: Centre[];
  centre: Centre | null;
  centreId: string | null;
  setCentre: (c: Centre) => void;
  isLoading: boolean;
  isError: boolean;
  refetch: () => Promise<unknown>;
}

const CentreContext = React.createContext<CentreContextValue | null>(null);

const STORAGE_KEY = "sims_current_centre_id";

async function fetchCentres(): Promise<Centre[]> {
  const { data } = await api.get<Centre[]>("/api/v1/centres");
  return data;
}

export function CentreProvider({ children }: { children: React.ReactNode }) {
  const { user } = useCurrentUser();
  const {
    data: centres = [],
    isLoading,
    isError,
    refetch,
  } = useQuery({
    queryKey: queryKeys.centres,
    queryFn: fetchCentres,
    staleTime: CACHE_POLICY.reference,
  });
  const [selectedCentreId, setSelectedCentreId] = React.useState<string | null>(
    () => {
      if (typeof window === "undefined") return null;
      return localStorage.getItem(STORAGE_KEY);
    },
  );

  const setCentre = React.useCallback((c: Centre) => {
    setSelectedCentreId(c.id);
    if (typeof window !== "undefined") localStorage.setItem(STORAGE_KEY, c.id);
  }, []);

  const databaseCentreId = user?.database_centre_id ?? null;
  const centre =
    centres.find((c) => c.id === selectedCentreId) ??
    centres.find((c) => c.id === databaseCentreId) ??
    centres[0] ??
    null;
  const centreId = centre?.id ?? null;

  const value: CentreContextValue = {
    centres,
    centre,
    centreId,
    setCentre,
    isLoading,
    isError,
    refetch,
  };

  return (
    <CentreContext.Provider value={value}>{children}</CentreContext.Provider>
  );
}

export function useCentre() {
  const ctx = React.useContext(CentreContext);
  if (!ctx) throw new Error("useCentre must be used within CentreProvider");
  return ctx;
}
