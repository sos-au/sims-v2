"use client";

import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { queryKeys } from "@/lib/query-keys";

/** An open page refreshes itself, so its numbers follow the gate. */
export const TODAYS_COUNT_REFRESH_MS = 60_000;

export type SlotMinutes = 30 | 60;

export interface TodaysCount {
  on_site_now: number;
  checked_in_today: number;
  as_of: string;
}

export interface TodaysCountSlot {
  slot_start: string;
  slot_end: string;
  check_ins: number;
  check_outs: number;
  currently_on_site: number;
  checked_in_so_far: number;
  in_progress: boolean;
  /** Set only on a time that happens twice today, because the clocks went back. */
  slot_start_zone: string | null;
  slot_end_zone: string | null;
}

export interface TodaysCountBreakdown extends TodaysCount {
  slot_minutes: SlotMinutes;
  slots: TodaysCountSlot[];
}

/** The two headline numbers. The address is open, so this needs no sign-in. */
export function useTodaysCount(enabled = true) {
  return useQuery({
    queryKey: queryKeys.todaysCount.counts(),
    enabled,
    staleTime: CACHE_POLICY.operational,
    refetchInterval: TODAYS_COUNT_REFRESH_MS,
    refetchIntervalInBackground: true,
    queryFn: async () => {
      const { data } = await api.get<TodaysCount>("/api/v1/todays-count");
      return data;
    },
  });
}

/**
 * Slots for holders of todays_count.breakdown at the database centre. The
 * reply carries the two numbers too, so a holder needs no other request.
 */
export function useTodaysCountBreakdown(
  slotMinutes: SlotMinutes,
  enabled: boolean,
) {
  return useQuery({
    queryKey: queryKeys.todaysCount.breakdown(slotMinutes),
    enabled,
    // The cards read this reply, so an older one kept for the other slot size
    // would step them back in time on a switch.
    gcTime: 0,
    staleTime: CACHE_POLICY.operational,
    refetchInterval: TODAYS_COUNT_REFRESH_MS,
    refetchIntervalInBackground: true,
    queryFn: async () => {
      const { data } = await api.get<TodaysCountBreakdown>(
        "/api/v1/todays-count/breakdown",
        { params: { slot_minutes: slotMinutes } },
      );
      return data;
    },
  });
}
