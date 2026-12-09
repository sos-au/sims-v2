"use client";

/**
 * Tour EOI data layer — a read-only mirror of the tour EOI system's verified
 * submissions for the EOI centre (Melbourne by default), synced by the backend.
 *  - GET  /tour-eoi/sevadars?search=&eoi=&match_status=&availability=&seva_category=
 *         &seva_area=&attendance_day=&attendance_period=&attendance_from=&attendance_to=&attendance_min=&attendance_max=&last_tour=&age_band=&age_min=&age_max=&gender=
 *         &answer=<question id>:<token>(repeatable)&sort=&offset=&limit=
 *         -> every active sevadar of the EOI centre (with their EOI) + EOIs not linked to one
 *  - GET  /tour-eoi/coverage -> Satsang completion report + filter catalog
 *  - POST /tour-eoi/sync -> TourEoiRun (a FAILED run is still a 200)
 *
 * The EOI centre is fixed by the backend (not the centre switcher). Every
 * datetime is UTC serialised with a trailing `Z`.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "@/lib/api";
import type {
  TourEoiCoverage,
  TourEoiRun,
  TourEoiSevadarList,
} from "@/lib/api-types";
import { CACHE_POLICY } from "@/lib/cache-policy";
import { feedback } from "@/lib/feedback";
import { queryKeys } from "@/lib/query-keys";
import type { TourHost } from "@/lib/tour-allocation";
import { EOI_PEOPLE_PAGE_SIZE } from "@/lib/tour-eoi";

export type TourEoiMatchStatus =
  | "MATCHED"
  | "CHECK_INITIALS"
  | "NOT_FOUND"
  | "AMBIGUOUS"
  | "INVALID_REFERENCE";

/** Filter value for the list endpoint — `unknown` selects not-recorded rows. */
export type TourEoiAvailabilityFilter = "yes" | "partial" | "no" | "unknown";
export type TourEoiEoiFilter = "all" | "submitted" | "not_submitted";
export type TourEoiAgeBand =
  "under_18" | "18_40" | "40_50" | "50_60" | "60_70" | "over_70" | "custom";
export type TourEoiAttendancePeriod = "12m" | "6m" | "1m" | "custom";
export type TourEoiGender = "M" | "F";
export type TourEoiSort = "name" | "attendance" | "submitted";
export type TourEoiSevaCategory = "Satsang" | "Property";
export type TourEoiAttendanceDay = "all" | "saturday" | "sunday";

/** The backend runs the sync inside the request (60 s run deadline), so the
 *  POST waits longer than the client's default 15 s timeout. */
export const SYNC_REQUEST_TIMEOUT_MS = 90_000;

export interface TourEoiSevadarParams {
  host?: TourHost;
  accessKey?: string;
  search?: string;
  eoi?: TourEoiEoiFilter;
  matchStatus?: string;
  availability?: string;
  sevaCategory?: TourEoiSevaCategory;
  sevaArea?: string;
  sevaSubArea?: string;
  /** Count attendance on every day (default) or only Saturdays / Sundays. */
  attendanceDay?: TourEoiAttendanceDay;
  /** Inclusive bounds on the attendance count. */
  attendanceMin?: number;
  attendanceMax?: number;
  /** A last-tour area name, `any` or `none`. */
  lastTour?: string;
  /** Count attendance over the last 12 / 6 / 1 months (default 12m) or a custom range. */
  attendancePeriod?: TourEoiAttendancePeriod;
  /** `yyyy-mm-dd`, inclusive; both are required with the `custom` period. */
  attendanceFrom?: string;
  attendanceTo?: string;
  /** A fixed age band, or `custom` with ageMin/ageMax (inclusive), from the recorded birth year. */
  ageBand?: TourEoiAgeBand;
  ageMin?: number;
  ageMax?: number;
  gender?: TourEoiGender;
  /** `<question id>:<yes|no|answered|unanswered|option:<text>>`, all must match. */
  answers?: string[];
  sort?: TourEoiSort;
  offset?: number;
  limit?: number;
  /** Skip the request (e.g. while the caller lacks `tour_eoi.read`). */
  enabled?: boolean;
}

/** Every active sevadar of the EOI centre with their EOI, plus EOIs not linked to one. */
export function useTourEoiSevadars(params: TourEoiSevadarParams) {
  const {
    host,
    accessKey = "",
    search,
    eoi = "all",
    matchStatus,
    availability,
    sevaCategory,
    sevaArea,
    sevaSubArea,
    attendanceDay = "all",
    attendancePeriod = "12m",
    attendanceFrom,
    attendanceTo,
    attendanceMin,
    attendanceMax,
    lastTour,
    ageBand,
    ageMin,
    ageMax,
    gender,
    answers = [],
    sort = "name",
    offset = 0,
    limit = EOI_PEOPLE_PAGE_SIZE,
    enabled = true,
  } = params;
  return useQuery({
    queryKey: [
      ...queryKeys.tourEoi.sevadars(
        search ?? "",
        eoi,
        matchStatus ?? "",
        availability ?? "",
        sevaCategory ?? "",
        sevaArea ?? "",
        sevaSubArea ?? "",
        attendanceDay,
        attendancePeriod,
        attendanceFrom ?? "",
        attendanceTo ?? "",
        attendanceMin ?? null,
        attendanceMax ?? null,
        lastTour ?? "",
        ageBand ?? "",
        ageMin ?? null,
        ageMax ?? null,
        gender ?? "",
        answers.join("\n"),
        sort,
        offset,
        limit,
      ),
      { host, accessKey },
    ],
    enabled,
    staleTime: CACHE_POLICY.operational,
    placeholderData: (prev, query) => {
      const scope = query?.queryKey.at(-1) as
        { host?: TourHost; accessKey: string } | undefined;
      return scope?.host === host && scope?.accessKey === accessKey
        ? prev
        : undefined;
    },
    queryFn: async () => {
      const { data } = await api.get<TourEoiSevadarList>(
        "/api/v1/tour-eoi/sevadars",
        {
          params: {
            ...(host ? { host } : {}),
            search: search || undefined,
            eoi,
            match_status: matchStatus || undefined,
            availability: availability || undefined,
            seva_category: sevaCategory || undefined,
            seva_area: sevaArea || undefined,
            seva_sub_area: sevaSubArea || undefined,
            attendance_day: attendanceDay,
            attendance_period: attendancePeriod,
            attendance_from: attendanceFrom || undefined,
            attendance_to: attendanceTo || undefined,
            attendance_min: attendanceMin,
            attendance_max: attendanceMax,
            last_tour: lastTour || undefined,
            age_band: ageBand || undefined,
            age_min: ageMin,
            age_max: ageMax,
            gender: gender || undefined,
            answer: answers.length ? answers : undefined,
            sort,
            offset,
            limit,
          },
          // FastAPI reads a repeated `answer=` key as a list (not axios's `answer[]=`).
          paramsSerializer: { indexes: null },
        },
      );
      return data;
    },
  });
}

/** Satsang-area completion report plus the Satsang/Property filter catalog. */
export function useTourEoiCoverage({
  enabled = true,
  host,
  accessKey = "",
}: { enabled?: boolean; host?: TourHost; accessKey?: string } = {}) {
  return useQuery({
    queryKey: [...queryKeys.tourEoi.coverage, { host, accessKey }],
    enabled,
    staleTime: CACHE_POLICY.operational,
    queryFn: async () => {
      const { data } = await api.get<TourEoiCoverage>(
        "/api/v1/tour-eoi/coverage",
        {
          params: host ? { host } : undefined,
        },
      );
      return data;
    },
  });
}

function httpStatus(err: unknown): number | undefined {
  return (err as { response?: { status?: number } } | null)?.response?.status;
}

/** No response (network drop / client timeout) or a gateway timeout: the run
 *  may still be going on the server, so the outcome is unknown. */
function outcomeUnknown(err: unknown): boolean {
  const status = httpStatus(err);
  return status === undefined || status === 504;
}

/**
 * Manual "Refresh now". The backend runs the sync synchronously and answers
 * with the run summary. Every outcome re-reads the list (and its status) once
 * the request settles; the mutation stays pending until that refetch lands.
 */
export function useRefreshTourEoi() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data } = await api.post<TourEoiRun>(
        "/api/v1/tour-eoi/sync",
        undefined,
        { timeout: SYNC_REQUEST_TIMEOUT_MS },
      );
      return data;
    },
    onSuccess: (run) => {
      if (run.status === "SUCCEEDED") {
        feedback.success({
          title:
            `Synced ${run.fetched} ${run.fetched === 1 ? "submission" : "submissions"} — ` +
            `${run.created} new, ${run.updated} updated, ${run.removed} removed`,
          description: run.warning || undefined,
        });
      } else {
        feedback.error(
          run.error ? `Refresh failed: ${run.error}` : "Refresh failed",
        );
      }
    },
    onError: (err) => {
      const status = httpStatus(err);
      if (status === 409) feedback.info("A sync is already running");
      else if (status === 429)
        feedback.warning("Please wait a minute before refreshing again");
      else if (!outcomeUnknown(err))
        feedback.errorFrom(err, {
          title: "Could not refresh tour EOIs",
          description: "Try again shortly.",
        });
      // Unknown outcome: reported in onSettled, after the status has been re-read.
    },
    onSettled: async (_run, err) => {
      await qc.invalidateQueries({ queryKey: queryKeys.tourEoi.all });
      if (err && outcomeUnknown(err))
        feedback.info("Refresh may still be running — status updated");
    },
  });
}
