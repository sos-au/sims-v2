"use client";

/**
 * Centre context — fetches centres from the API and defaults to this
 * installation's database centre (GET /users/me). A mid-session switch is
 * kept in React state; only "All" is restored from localStorage on reload so
 * the site centre stays the default. "All" omits the centre filter so list
 * APIs return every centre the caller can access.
 */
import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import type { Centre } from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { queryKeys } from "@/lib/query-keys";
import { getDisplayTimeZone, setDisplayTimeZone } from "@/lib/utils";

/** Persisted when the user picks "All" in the centre switcher. */
export const ALL_CENTRES_STORAGE_VALUE = "__all__";

interface CentreContextValue {
  centres: Centre[];
  /** Selected centre, or null when "All" is selected / none resolved yet. */
  centre: Centre | null;
  centreId: string | null;
  /** True when the switcher is on "All" (cross-centre lists). */
  isAllCentres: boolean;
  /** True when list queries may run (a specific centre or All). */
  listEnabled: boolean;
  setCentre: (c: Centre) => void;
  setAllCentres: () => void;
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

function readInitialSelection(): string | null {
  if (typeof window === "undefined") return null;
  const stored = localStorage.getItem(STORAGE_KEY);
  // Only restore "All". Specific centre ids are ignored so each load defaults
  // to database_centre_id rather than the last switched centre.
  return stored === ALL_CENTRES_STORAGE_VALUE ? stored : null;
}

export function CentreProvider({ children }: { children: React.ReactNode }) {
  const { user, isQrOnly, isTourOnly, isError: userError } = useCurrentUser();
  // Set during render so every child formats in the database centre zone on its first paint.
  setDisplayTimeZone(user?.database_centre_timezone);
  const {
    data: centres = [],
    isLoading,
    isError,
    refetch,
  } = useQuery({
    queryKey: queryKeys.centres,
    queryFn: fetchCentres,
    staleTime: CACHE_POLICY.reference,
    enabled: !!user && !userError && !isQrOnly && !isTourOnly,
  });
  const [selectedCentreId, setSelectedCentreId] = React.useState<string | null>(
    readInitialSelection,
  );

  const persistSelection = React.useCallback((value: string) => {
    setSelectedCentreId(value);
    if (typeof window !== "undefined") localStorage.setItem(STORAGE_KEY, value);
  }, []);

  const setCentre = React.useCallback(
    (c: Centre) => {
      persistSelection(c.id);
    },
    [persistSelection],
  );

  const setAllCentres = React.useCallback(() => {
    persistSelection(ALL_CENTRES_STORAGE_VALUE);
  }, [persistSelection]);

  const isAllCentres = selectedCentreId === ALL_CENTRES_STORAGE_VALUE;
  const databaseCentreId = user?.database_centre_id ?? null;
  // Session pick (after switch) → database centre → first centre in the list.
  const centre = isAllCentres
    ? null
    : (centres.find((c) => c.id === selectedCentreId) ??
      centres.find((c) => c.id === databaseCentreId) ??
      centres[0] ??
      null);
  const centreId = centre?.id ?? null;
  const listEnabled = !isLoading && (isAllCentres || !!centreId);

  const value: CentreContextValue = {
    centres,
    centre,
    centreId,
    isAllCentres,
    listEnabled,
    setCentre,
    setAllCentres,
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

/** The database centre's IANA zone; every date and time on screen uses it. */
export function useDisplayTimeZone(): string {
  useCentre();
  return getDisplayTimeZone();
}
