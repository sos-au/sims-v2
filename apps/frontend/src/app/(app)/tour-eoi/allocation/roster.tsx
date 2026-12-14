"use client";

import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  SectionSurface as SimsSectionSurface,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import {
  Fragment,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Tabs } from "@base-ui/react/tabs";
import { Popover } from "@base-ui/react/popover";
import Link from "next/link";
import { ApplicantAvatar } from "./applicant-avatar";
import { ApplicantReviewProvider } from "./applicant-review-sheet";
import { AreaBoard } from "./area-board";
import { allocationSubAreaName } from "./area-path";
import {
  computeTeamBreakdown,
  currentPlacementApplicant,
} from "./team-breakdown";
import { TeamSummary } from "./team-summary";
import { PlacementForm } from "./placement-form";
import { BulkDeallocation } from "./bulk-deallocation";
import {
  AllocationSpreadsheet,
  ReviewedAvailability,
} from "./allocation-spreadsheet";
import {
  RosterPageCheckbox,
  RosterSelectMatching,
  RosterSelection,
  SELECTION_LIMIT,
} from "./roster-selection";
import { ResizableRosterTable } from "./resizable-roster-table";
import {
  nextSort,
  orderRows,
  SortHeader,
  type TableSort,
} from "./allocation-sort";
import {
  RosterPlacementControls,
  type RowTrigger,
} from "./roster-placement-controls";
import { SavedAllocationEditor } from "./saved-allocation-editor";
import { EventSeva } from "./event-seva";
import { RosterGuestMatchDialog } from "./guests";
import { Pagination } from "@/components/pagination";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import { feedback } from "@/lib/feedback";
import { EOI_PEOPLE_PAGE_SIZE } from "@/lib/tour-eoi";
import {
  tourRoleLabel,
  type TourAllocationRole,
  type TourHost,
} from "@/lib/tour-allocation";
import {
  useChangeTourAllocation,
  type AllocationAttendanceWindow,
} from "@/lib/tour-allocation-api";
import {
  ageFilterFor,
  attendanceWindowLabel,
  initialFilters,
  matchesApplicant,
  matchesAvailability,
  matchesGender,
  nextRosterSort,
  reviewOptions,
  ROSTER_SORT_OPTIONS,
  rosterSortValue,
  sortRoster,
  sourceDisplayName,
  sourceKey,
  ReviewFilters,
  ReviewRow,
  type Filters,
  type RosterSort,
} from "./roster-review";
import { FilterSelect } from "./filter-select";
import { matchesSevaType } from "./roster-current-seva";
import styles from "./workspace.module.css";

type Placement = TourAllocationWorkspace["assignments"][number];
const savedColumns = [
  "Applicant",
  "Source centre",
  "Seva area",
  "Reviewed availability",
  "Notes",
] as const;
type SavedSort = TableSort<(typeof savedColumns)[number]>;

function savedArea(
  a: Placement,
  targets: ReadonlyMap<string, TourAllocationWorkspace["targets"][number]>,
) {
  const target = targets.get(a.target_id);
  return allocationSubAreaName(
    target?.label ?? a.target_label,
    target?.sub_area_name ?? a.sub_area_name,
  );
}

export function AllocationRoster({
  attendanceWindow,
  changeAttendanceWindow,
  attendancePending = false,
  host,
  data,
  accessKey,
  canPlanDemand,
  canManageIdentities = false,
  canOpenProfile,
  rosterTools,
}: {
  attendanceWindow: AllocationAttendanceWindow;
  changeAttendanceWindow: (next: AllocationAttendanceWindow) => void;
  attendancePending?: boolean;
  host: TourHost;
  data: TourAllocationWorkspace;
  accessKey: string;
  canPlanDemand: boolean;
  canManageIdentities?: boolean;
  canOpenProfile?: (centreId: string) => boolean;
  rosterTools?: ReactNode;
}) {
  const [filters, setFilters] = useState<Filters>(initialFilters);
  const [allocationFilters, setAllocationFilters] = useState(initialFilters);
  const [tab, setTab] = useState<"roster" | "allocations" | "areas">("roster");
  const [findingAreaId, setFindingAreaId] = useState("");
  const [requestedAreaId, setRequestedAreaId] = useState("");
  const findHeading = useRef<HTMLHeadingElement>(null);
  const savedHeading = useRef<HTMLHeadingElement>(null);
  const [matchingGuest, setMatchingGuest] = useState<{
    id: string;
    name: string;
  } | null>(null);
  const matchTrigger = useRef<HTMLButtonElement>(null);
  const rosterHeading = useRef<HTMLHeadingElement>(null);
  const [columnToolsHost, setColumnToolsHost] = useState<HTMLDivElement | null>(
    null,
  );
  function closeGuestMatch() {
    setMatchingGuest(null);
    requestAnimationFrame(() => {
      const button = matchTrigger.current;
      (button?.isConnected ? button : rosterHeading.current)?.focus();
    });
  }
  const [rowDraft, setRowDraft] = useState<{
    submissionId: string;
    anchor: RowTrigger;
    baseline?: Placement;
    initialRole?: TourAllocationRole;
    openArea: boolean;
  } | null>(null);
  const directId = rowDraft?.submissionId;
  const [bulkOpen, setBulkOpen] = useState(false);
  const assignHeading = useRef<HTMLHeadingElement>(null);
  const returnFocus = useRef<() => void>(() => {});
  const [restoreAfterClose, setRestoreAfterClose] = useState<
    (() => void) | null
  >(null);
  const [peoplePage, setPeoplePage] = useState(0);
  const [rosterSort, setRosterSort] = useState<RosterSort>(null);
  const [assignmentPage, setAssignmentPage] = useState(0);
  const [savedSort, setSavedSort] = useState<SavedSort>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [editing, setEditing] = useState<Placement | null>(null);
  const editTrigger = useRef<HTMLButtonElement>(null);
  function closeEdit() {
    const trigger = editTrigger.current;
    setEditing(null);
    requestAnimationFrame(() => {
      if (trigger?.isConnected) {
        (trigger.disabled ? trigger.closest("tr") : trigger)?.focus();
      }
    });
  }
  const [removing, setRemoving] = useState<Placement | null>(null);
  const change = useChangeTourAllocation(host, data.event_id ?? "");
  // The save promise can resolve before React has re-enabled the row controls.
  // Restore focus after that render, using a neighbouring row if the filter removed this one.
  useEffect(() => {
    if (!restoreAfterClose || change.isPending || rowDraft || bulkOpen) return;
    const frame = requestAnimationFrame(() => {
      restoreAfterClose();
      setRestoreAfterClose(null);
    });
    return () => cancelAnimationFrame(frame);
  }, [restoreAfterClose, change.isPending, rowDraft, bulkOpen]);
  const event = data.events.find((e) => e.id === data.event_id);
  const archived = event?.archived ?? false;
  const activeTab = archived ? "allocations" : tab;
  const canReviewAvailability = data.can_review_availability === true;
  const resetRosterPage = () => {
    setRowDraft(null);
    setPeoplePage(0);
  };
  const attendanceLabel = attendanceWindowLabel(attendanceWindow);
  function applyAttendanceWindow(next: AllocationAttendanceWindow) {
    if (
      next.period === attendanceWindow.period &&
      (next.period !== "custom" ||
        (attendanceWindow.period === "custom" &&
          next.from === attendanceWindow.from &&
          next.to === attendanceWindow.to))
    )
      return;
    resetRosterPage();
    setSelected([]);
    setBulkOpen(false);
    changeAttendanceWindow(next);
  }
  const options = useMemo(() => reviewOptions(data), [data]);
  const source = options.centres.find((c) => c.key === filters.centre);
  const bySubmission = useMemo(() => {
    // A returning sevadar can have a newer EOI than their saved placement.
    // Never match guests by name or by a reference from a different centre.
    const currentEoi = new Map(
      data.candidates
        .filter((c) => c.sevadar_id)
        .map((c) => [c.sevadar_id!, c.submission_id]),
    );
    const m = new Map<string, Placement[]>();
    for (const placement of data.assignments) {
      const linked =
        placement.sevadar_id && currentEoi.get(placement.sevadar_id);
      for (const id of new Set([
        placement.submission_id,
        ...(linked ? [linked] : []),
      ])) {
        const list = m.get(id);
        if (list) list.push(placement);
        else m.set(id, [placement]);
      }
    }
    return m;
  }, [data.assignments, data.candidates]);
  const findingArea = data.targets.find(
    (target) => target.id === findingAreaId,
  );
  const findingId = findingArea ? findingAreaId : "";
  const placesLeft = findingArea
    ? findingArea.required_count - findingArea.assigned_count
    : 0;
  const alreadyInArea = useMemo(() => {
    const ids = new Set<string>();
    if (findingId) {
      for (const [id, placements] of bySubmission) {
        if (placements.some((placement) => placement.target_id === findingId))
          ids.add(id);
      }
    }
    return ids;
  }, [bySubmission, findingId]);
  const { people, placementCounts } = useMemo(() => {
    // Count applicants (not placements) under the other active filters.
    // Someone with two areas still appears once in the Assigned view.
    const scope = { ...filters, placement: "" };
    const matchesAge = ageFilterFor(filters);
    const people: TourAllocationWorkspace["candidates"] = [];
    const placementCounts = { all: 0, assigned: 0, unassigned: 0 };
    for (const c of data.candidates) {
      const placements = bySubmission.get(c.submission_id) ?? [];
      if (
        alreadyInArea.has(c.submission_id) ||
        !matchesApplicant(c, scope, placements, matchesAge)
      )
        continue;
      const state = placements.length ? "assigned" : "unassigned";
      placementCounts.all++;
      placementCounts[state]++;
      if (!filters.placement || filters.placement === state) people.push(c);
    }
    // Sort every match before paging, so later pages continue the order.
    return {
      people: sortRoster(people, rosterSort, bySubmission),
      placementCounts,
    };
  }, [data.candidates, filters, bySubmission, alreadyInArea, rosterSort]);
  function changeRosterSort(next: RosterSort) {
    setRosterSort(next);
    resetRosterPage();
  }
  const candidateById = useMemo(
    () => new Map(data.candidates.map((c) => [c.submission_id, c])),
    [data.candidates],
  );
  // Describe the team, not the search results or the current page.
  const teamStats = useMemo(
    () =>
      activeTab === "allocations"
        ? computeTeamBreakdown(
            data.assignments,
            candidateById,
            allocationFilters.targetId,
          )
        : null,
    [activeTab, data.assignments, candidateById, allocationFilters.targetId],
  );
  // Placement history also includes people whose EOI is no longer eligible.
  // Keep them reviewable with name/centre filters even when not in candidates.
  const targetById = useMemo(
    () => new Map(data.targets.map((t) => [t.id, t])),
    [data.targets],
  );
  const assigned = useMemo(() => {
    const term = allocationFilters.term.trim().toLowerCase();
    const matches = data.assignments.filter((a) => {
      const candidate = candidateById.get(a.submission_id);
      const currentApplicant = currentPlacementApplicant(a, candidateById);
      return (
        (!allocationFilters.targetId ||
          allocationFilters.targetId === a.target_id) &&
        (!allocationFilters.centre ||
          sourceKey(a) === allocationFilters.centre) &&
        (archived ||
          (matchesGender(allocationFilters.gender, currentApplicant) &&
            matchesSevaType(allocationFilters.sevaType, currentApplicant) &&
            matchesAvailability(allocationFilters, currentApplicant))) &&
        (!term ||
          [a.display_name, a.sevadar_id, candidate?.external_reference_id].some(
            (v) => v?.toLowerCase().includes(term),
          ))
      );
    });
    if (
      !savedSort ||
      (savedSort.key === "Reviewed availability" && !canReviewAvailability)
    )
      return matches;
    return orderRows(matches, savedSort.direction, (a) => {
      switch (savedSort.key) {
        case "Applicant":
          return a.display_name;
        case "Source centre":
          return sourceDisplayName(a);
        case "Seva area":
          return savedArea(a, targetById);
        case "Notes":
          return a.notes?.trim() || null;
        case "Reviewed availability":
          if (a.reviewed_tour_available != null)
            return a.reviewed_tour_available ? 0 : 2;
          return a.reviewed_availability != null || a.reviewed_comment
            ? 1
            : null;
      }
    });
  }, [
    allocationFilters,
    data.assignments,
    candidateById,
    archived,
    savedSort,
    canReviewAvailability,
    targetById,
  ]);
  const page = (n: number, count: number) =>
    Math.min(n, Math.max(0, Math.ceil(count / EOI_PEOPLE_PAGE_SIZE) - 1));
  const p = page(peoplePage, people.length),
    ap = page(assignmentPage, assigned.length);
  const matchingIds = people.map((c) => c.submission_id);
  const pickedIds = new Set(selected);
  const hiddenCount =
    selected.length - matchingIds.filter((id) => pickedIds.has(id)).length;
  const pagePeople = people.slice(
    p * EOI_PEOPLE_PAGE_SIZE,
    (p + 1) * EOI_PEOPLE_PAGE_SIZE,
  );
  const canAssign = !!event && !archived && data.targets.length > 0;
  const selectionDisabled = !canAssign || change.isPending || attendancePending;
  // Filter changes preserve the basket; losing roster eligibility does not.
  // Review an updated basket explicitly if the server removes someone mid-edit.
  const eligibleSelection = selected.filter(
    (id) => candidateById.has(id) && !alreadyInArea.has(id),
  );
  if (eligibleSelection.length < selected.length) {
    setSelected(eligibleSelection);
    setBulkOpen(false);
  }
  if (bulkOpen && !canAssign) setBulkOpen(false);
  const baselineId = rowDraft?.baseline?.id;
  const latestPlacement =
    rowDraft && baselineId
      ? bySubmission
          .get(rowDraft.submissionId)
          ?.find((a) => a.id === baselineId)
      : undefined;
  if (
    directId &&
    (!canAssign ||
      !candidateById.has(directId) ||
      alreadyInArea.has(directId) ||
      (rowDraft?.baseline && !latestPlacement))
  )
    setRowDraft(null);
  const picked = directId ? [directId] : bulkOpen ? selected : [];
  function startFindingPeople(targetId: string) {
    const target = targetById.get(targetId);
    if (!canAssign || !target || target.assigned_count >= target.required_count)
      return;
    setFindingAreaId(targetId);
    setFilters(initialFilters);
    setPeoplePage(0);
    setSelected([]);
    setBulkOpen(false);
    setRowDraft(null);
    setTab("roster");
    requestAnimationFrame(() => findHeading.current?.focus());
  }
  async function assignFromBoard(
    targetId: string,
    ids: string[],
    role: TourAllocationRole,
    notes: string,
  ) {
    const target = targetById.get(targetId);
    if (
      selectionDisabled ||
      !target ||
      !ids.length ||
      ids.length >
        Math.min(
          SELECTION_LIMIT,
          target.required_count - target.assigned_count,
        ) ||
      new Set(ids).size !== ids.length ||
      ids.some(
        (id) =>
          !candidateById.has(id) ||
          bySubmission.get(id)?.some((p) => p.target_id === targetId),
      )
    )
      throw new Error(
        "The applicants or places available have changed. Review your selection.",
      );
    const body = { target_id: targetId, role, notes };
    await change.mutateAsync(
      ids.length === 1
        ? { action: "create", body: { ...body, submission_id: ids[0] } }
        : { action: "bulk", body: { ...body, submission_ids: ids } },
    );
    feedback.success(
      `${ids.length === 1 ? "1 person" : ids.length + " people"} assigned to ${allocationSubAreaName(target.label, target.sub_area_name)}`,
    );
  }
  const save = async (
    target_id: string,
    notes: string,
    role: TourAllocationRole,
  ) => {
    const body = { target_id, notes, role };
    try {
      if (picked.length === 1)
        await change.mutateAsync({
          action: "create",
          body: { ...body, submission_id: picked[0] },
        });
      else if (picked.length > 1 && picked.length <= SELECTION_LIMIT)
        await change.mutateAsync({
          action: "bulk",
          body: { ...body, submission_ids: picked },
        });
      else return;
      const area = targetById.get(target_id)?.label ?? "seva area";
      const who =
        picked.length === 1
          ? (candidateById.get(picked[0])?.display_name ?? "1 person")
          : `${picked.length} people`;
      feedback.success(`${who} assigned to ${area}`);
      closeDraft();
      if (!directId) setSelected([]);
    } catch (err) {
      feedback.errorFrom(err, {
        title: "Allocation not saved",
        description: "Review the current places and try again.",
      });
    }
  };
  function selectPeople(ids: string[], checked: boolean) {
    if (selectionDisabled) return;
    setBulkOpen(false);
    setSelected((previous) => {
      const next = new Set(previous);
      for (const id of ids) {
        if (!checked) next.delete(id);
        else if (next.size < SELECTION_LIMIT && candidateById.has(id))
          next.add(id);
      }
      return [...next];
    });
  }
  function closeDraft() {
    const restore = returnFocus.current;
    setRestoreAfterClose(() => restore);
    setRowDraft(null);
    setBulkOpen(false);
  }
  function openRowDraft(
    submissionId: string,
    trigger: RowTrigger,
    baseline?: Placement,
    initialRole?: TourAllocationRole,
  ) {
    if (selectionDisabled || baseline?.eligible === false) return;
    const row = trigger.closest("tr");
    const neighbours = [row?.nextElementSibling, row?.previousElementSibling];
    returnFocus.current = () => {
      // A save can remove this applicant from the Unassigned or area-filling view.
      const nearbyRow = [row, ...neighbours].find((r) => r?.isConnected);
      const nearby = Array.from(
        nearbyRow?.querySelectorAll<HTMLElement>(
          "[data-roster-disclosure]:not(:disabled), [data-row-area]:not(:disabled)",
        ) ?? [],
      ).find((control) => control.getClientRects().length);
      (trigger.isConnected && !trigger.disabled
        ? trigger
        : (nearby ?? rosterHeading.current)
      )?.focus({ preventScroll: true });
    };
    setBulkOpen(false);
    setRowDraft({
      submissionId,
      anchor: trigger,
      baseline,
      initialRole,
      openArea: !initialRole && !baseline && !findingId,
    });
  }
  const editor =
    rowDraft?.baseline && latestPlacement ? (
      <SavedAllocationEditor
        key={JSON.stringify([
          directId,
          rowDraft.baseline.id,
          rowDraft.baseline.version,
        ])}
        host={host}
        inline
        initialRole={rowDraft.initialRole}
        openAreaOnMount={rowDraft.openArea}
        baseline={rowDraft.baseline}
        latest={latestPlacement}
        data={data}
        pending={change.isPending || attendancePending}
        update={change.mutateAsync}
        close={closeDraft}
        reload={() =>
          setRowDraft({
            ...rowDraft,
            baseline: latestPlacement,
            openArea: false,
          })
        }
      />
    ) : canAssign && picked.length > 0 && picked.length <= SELECTION_LIMIT ? (
      <PlacementForm
        key={JSON.stringify([directId, findingId])}
        host={host}
        inline={!!rowDraft}
        initialRole={rowDraft?.initialRole}
        openAreaOnMount={rowDraft?.openArea}
        initialTargetId={findingId}
        teamPreview={{
          assignments: data.assignments,
          candidateById,
          pickedSubmissionIds: picked,
        }}
        personName={
          directId && picked.length === 1
            ? candidateById.get(directId)?.display_name
            : undefined
        }
        headingRef={assignHeading}
        hiddenCount={bulkOpen ? hiddenCount : undefined}
        targets={data.targets}
        count={picked.length}
        pending={change.isPending}
        placements={picked.flatMap((id) => bySubmission.get(id) ?? [])}
        onSave={save}
        onCancel={closeDraft}
      />
    ) : null;
  return (
    <Tabs.Root
      className={styles.section}
      value={activeTab}
      onValueChange={(value) => {
        if (value !== "roster" && value !== "allocations" && value !== "areas")
          return;
        setTab(value);
        setMatchingGuest(null);
        setEditing(null);
        setRemoving(null);
        setBulkOpen(false);
        setRowDraft(null);
      }}
    >
      {data.event_id && (
        <Tabs.List
          className="tabs"
          aria-label="Tour allocation views"
          activateOnFocus
        >
          {!archived && (
            <Tabs.Tab
              className={`tab${activeTab === "roster" ? " on" : ""}`}
              value="roster"
            >
              Roster
            </Tabs.Tab>
          )}
          <Tabs.Tab
            className={`tab${activeTab === "allocations" ? " on" : ""}`}
            value="allocations"
          >
            Allocations ({data.assignments.length.toLocaleString()})
          </Tabs.Tab>
          {!archived && (
            <Tabs.Tab
              className={`tab${activeTab === "areas" ? " on" : ""}`}
              value="areas"
            >
              Area board
            </Tabs.Tab>
          )}
        </Tabs.List>
      )}
      {data.event_id && !archived && (
        <Tabs.Panel value="areas" className={styles.tabPanel}>
          <AreaBoard
            key={data.event_id}
            host={host}
            targets={data.targets}
            candidates={data.candidates}
            bySubmission={bySubmission}
            pending={selectionDisabled}
            onAssignPeople={assignFromBoard}
            onFindPeople={(id) => {
              if (selected.length) setRequestedAreaId(id);
              else startFindingPeople(id);
            }}
            onViewTeam={(targetId) => {
              setAllocationFilters({ ...initialFilters, targetId });
              setAssignmentPage(0);
              setTab("allocations");
              requestAnimationFrame(() => savedHeading.current?.focus());
            }}
          />
        </Tabs.Panel>
      )}
      {!archived && (
        <Tabs.Panel value="roster" className={styles.tabPanel}>
          {rosterTools}
          {findingArea && (
            <SimsSectionSurface
              className={`card ${styles.findArea}`}
              aria-label="Area selection"
            >
              <div>
                <h2 ref={findHeading} tabIndex={-1}>
                  Finding people for{" "}
                  {allocationSubAreaName(
                    findingArea.label,
                    findingArea.sub_area_name,
                  )}
                </h2>
                <p className={styles.subtle}>
                  {placesLeft > 0
                    ? `${placesLeft} ${placesLeft === 1 ? "place" : "places"} left.`
                    : "This area is full."}{" "}
                  People already allocated here are hidden.
                </p>
              </div>
              <SimsActionButton
                type="button"
                className="btn btn-outline btn-sm"
                onClick={() => {
                  setFindingAreaId("");
                  resetRosterPage();
                  setBulkOpen(false);
                  requestAnimationFrame(() => rosterHeading.current?.focus());
                }}
              >
                Clear area
              </SimsActionButton>
            </SimsSectionSurface>
          )}
          <SimsSurface className={`card rotation-board ${styles.filterPanel}`}>
            <ReviewFilters
              attendanceWindow={attendanceWindow}
              placementCounts={placementCounts}
              onAttendanceWindow={applyAttendanceWindow}
              filters={filters}
              options={options}
              allocationsView={false}
              update={(k, v) => {
                resetRosterPage();
                setFilters((f) => {
                  if (k === "current")
                    return { ...f, current: v, currentSubArea: "" };
                  if (k === "previous")
                    return { ...f, previous: v, previousSubArea: "" };
                  if (k === "ageBand")
                    return { ...f, ageBand: v, ageMin: "", ageMax: "" };
                  if (k !== "attendance") return { ...f, [k]: v };
                  const attendance = v as Filters["attendance"];
                  return {
                    ...f,
                    attendance,
                    attendanceCount:
                      attendance && attendance !== "unavailable"
                        ? f.attendanceCount
                        : "",
                    attendanceUpper:
                      attendance === "between" ? f.attendanceUpper : "",
                  };
                });
              }}
              clear={() => {
                resetRosterPage();
                setFilters(initialFilters);
                applyAttendanceWindow({ period: "12m" });
              }}
            />
          </SimsSurface>
          {attendancePending && (
            <p role="status">Updating attendance for the selected period…</p>
          )}
          <SimsSectionSurface
            hidden={attendancePending}
            aria-label="Allocation workspace"
            className={`card rotation-board ${styles.workspace}`}
          >
            <header
              className={styles.rosterHead}
              data-has-selection={pickedIds.size > 0}
            >
              <div className={pickedIds.size ? "sr-only" : styles.rosterTitle}>
                <h2 ref={rosterHeading} tabIndex={-1}>
                  Allocation roster
                </h2>
                <span className={styles.subtle} role="status">
                  {people.length.toLocaleString()} eligible{" "}
                  {people.length === 1 ? "person" : "people"}
                  {people.length !== data.candidates.length
                    ? ` of ${data.candidates.length.toLocaleString()}`
                    : ""}
                </span>
              </div>
              <RosterSelection
                selected={pickedIds}
                hiddenCount={hiddenCount}
                disabled={selectionDisabled}
                pending={change.isPending}
                open={bulkOpen}
                deallocate={
                  selected.length > 1 && !archived ? (
                    <BulkDeallocation
                      key={data.event_id}
                      selected={selected}
                      bySubmission={bySubmission}
                      pending={change.isPending}
                      hidden={hiddenCount}
                      onRemove={async (body) => {
                        await change.mutateAsync({
                          action: "bulk-delete",
                          body,
                        });
                        setSelected([]);
                        setRowDraft(null);
                        setBulkOpen(false);
                        feedback.success(
                          `Removed ${body.assignments.length} ${body.assignments.length === 1 ? "allocation" : "allocations"}`,
                        );
                      }}
                    />
                  ) : null
                }
                onClear={() => {
                  setSelected([]);
                  setBulkOpen(false);
                }}
                onAssign={(button) => {
                  returnFocus.current = () =>
                    (button.isConnected
                      ? button
                      : rosterHeading.current
                    )?.focus({
                      preventScroll: true,
                    });
                  setRowDraft(null);
                  setBulkOpen((open) => !open);
                }}
              />
              <div className={styles.rosterTools}>
                <RosterSelectMatching
                  matchingIds={matchingIds}
                  selected={pickedIds}
                  disabled={selectionDisabled}
                  onSelect={selectPeople}
                />
                <div ref={setColumnToolsHost} />
              </div>
            </header>
            {data.event_id && !data.targets.length && (
              <p role="note">
                No planned places for this event. Add demand to enable
                allocation.
                {canPlanDemand && (
                  <>
                    {" "}
                    <Link href="/allocation">
                      Set up planned places in demand planning
                    </Link>
                  </>
                )}
              </p>
            )}
            {!data.event_id && people.length > 0 && (
              <p role="note">
                Choose a Master Tour event above to select EOIs.
              </p>
            )}
            {bulkOpen && !directId && editor && (
              <Dialog
                open
                onOpenChange={(open) => {
                  if (!open && !change.isPending) closeDraft();
                }}
              >
                <DialogContent
                  aria-label="Assign selected applicants"
                  className={styles.bulkDialog}
                  showCloseButton={false}
                  initialFocus={assignHeading}
                  finalFocus={false}
                >
                  {editor}
                </DialogContent>
              </Dialog>
            )}
            {rowDraft && editor && (
              <Popover.Root
                key={
                  rowDraft.submissionId + ":" + (rowDraft.baseline?.id ?? "new")
                }
                open
                modal={false}
                onOpenChange={(open, details) => {
                  if (open) return;
                  const { reason, event: interaction } = details;
                  // A native select can dispatch a click on the original control
                  // after its change event has already opened the editor.
                  const target =
                    reason === "focus-out" && interaction instanceof FocusEvent
                      ? interaction.relatedTarget
                      : interaction.target;
                  if (
                    change.isPending ||
                    ((reason === "outside-press" || reason === "focus-out") &&
                      target instanceof Node &&
                      rowDraft.anchor.contains(target))
                  ) {
                    details.cancel();
                    return;
                  }
                  if (reason === "escape-key") closeDraft();
                  else setRowDraft(null);
                }}
              >
                <Popover.Portal>
                  <Popover.Positioner
                    anchor={rowDraft.anchor}
                    positionMethod="fixed"
                    align="end"
                    sideOffset={6}
                    collisionPadding={8}
                    className={styles.rowEditorPositioner}
                  >
                    <Popover.Popup
                      aria-label={`Allocate seva for ${candidateById.get(rowDraft.submissionId)?.display_name ?? "applicant"}`}
                      initialFocus={false}
                      finalFocus={false}
                      className={styles.rowEditorPopup}
                    >
                      {editor}
                    </Popover.Popup>
                  </Popover.Positioner>
                </Popover.Portal>
              </Popover.Root>
            )}
            {people.length ? (
              <ApplicantReviewProvider>
                <ResizableRosterTable
                  attendanceLabel={attendanceLabel}
                  toolsContainer={columnToolsHost}
                  sort={rosterSort}
                  onSort={(key) =>
                    changeRosterSort(nextRosterSort(rosterSort, key))
                  }
                  sortControl={
                    <FilterSelect
                      label="Sort"
                      value={rosterSortValue(rosterSort)}
                      onChange={(e) =>
                        changeRosterSort(
                          ROSTER_SORT_OPTIONS.find(
                            (o) => o.value === e.target.value,
                          )?.sort ?? null,
                        )
                      }
                    >
                      {ROSTER_SORT_OPTIONS.map((o) => (
                        <option key={o.value} value={o.value}>
                          {o.label}
                        </option>
                      ))}
                    </FilterSelect>
                  }
                  selectionControl={
                    <RosterPageCheckbox
                      pageIds={pagePeople.map((person) => person.submission_id)}
                      selected={pickedIds}
                      disabled={selectionDisabled}
                      onSelect={selectPeople}
                    />
                  }
                >
                  <tbody>
                    {pagePeople.map((c) => (
                      <ReviewRow
                        key={c.submission_id}
                        host={host}
                        placements={bySubmission.get(c.submission_id) ?? []}
                        attendanceLabel={attendanceLabel}
                        candidate={c}
                        allocationControls={
                          <RosterPlacementControls
                            host={host}
                            name={c.display_name}
                            placements={bySubmission.get(c.submission_id) ?? []}
                            disabled={selectionDisabled}
                            removalPending={change.isPending}
                            onRemove={data.event_id ? setRemoving : undefined}
                            onOpen={(trigger, baseline, role) =>
                              openRowDraft(
                                c.submission_id,
                                trigger,
                                baseline,
                                role,
                              )
                            }
                            activePlacementId={
                              directId === c.submission_id
                                ? (rowDraft?.baseline?.id ?? "new")
                                : undefined
                            }
                          />
                        }
                        checked={pickedIds.has(c.submission_id)}
                        disabled={selectionDisabled}
                        selectionAtLimit={pickedIds.size >= SELECTION_LIMIT}
                        onCheck={(checked) =>
                          selectPeople([c.submission_id], checked)
                        }
                        onFindMatch={
                          canManageIdentities &&
                          data.event_id &&
                          c.identity_mode === "guest" &&
                          !c.sevadar_id
                            ? (button) => {
                                matchTrigger.current = button;
                                setMatchingGuest({
                                  id: c.submission_id,
                                  name: c.display_name,
                                });
                              }
                            : undefined
                        }
                        profileHref={
                          c.sevadar_id &&
                          data.event_id &&
                          c.profile_centre_id &&
                          canOpenProfile?.(c.profile_centre_id)
                            ? `/sevadars/${encodeURIComponent(c.sevadar_id)}?from=${encodeURIComponent(`/tour-eoi/allocation/${host}/${data.event_id}`)}&fromLabel=Tour%20allocation`
                            : undefined
                        }
                      />
                    ))}
                  </tbody>
                </ResizableRosterTable>
              </ApplicantReviewProvider>
            ) : (
              <p>
                {source?.eligible === 0
                  ? `No eligible EOIs from ${source.label} are in the synced roster.`
                  : data.candidates.length === 0
                    ? "No eligible EOIs are in the synced roster."
                    : findingArea
                      ? "No people match this area search. Adjust the filters or clear the area to see more people."
                      : `No eligible EOIs${source ? " from " + source.label : ""} match these filters. Clear filters to see the full roster.`}
              </p>
            )}
            <div className={styles.paging}>
              <Pagination
                page={p}
                pageSize={EOI_PEOPLE_PAGE_SIZE}
                total={people.length}
                onPage={(next) => {
                  setPeoplePage(next);
                  setRowDraft(null);
                }}
              />
            </div>
          </SimsSectionSurface>
        </Tabs.Panel>
      )}
      {data.event_id && (
        <Tabs.Panel value="allocations" className={styles.tabPanel}>
          {!archived &&
            canReviewAvailability &&
            activeTab === "allocations" && (
              <AllocationSpreadsheet
                key={JSON.stringify([accessKey, host, data.event_id])}
                host={host}
                eventId={data.event_id}
                eventName={
                  data.events.find((e) => e.id === data.event_id)?.name ??
                  "Selected event"
                }
                hasRows={data.assignments.length > 0}
              />
            )}
          {event && (
            <EventSeva
              key={`${host}:${event.id}:${accessKey}`}
              host={host}
              event={event}
              accessKey={accessKey}
              canPublish={data.can_publish_event_seva === true}
              draftCount={data.assignments.length}
            />
          )}
          <SimsSurface className={`card rotation-board ${styles.filterPanel}`}>
            <ReviewFilters
              filters={allocationFilters}
              options={options}
              allocationsView
              archived={archived}
              update={(key, value) => {
                setAllocationFilters((f) => ({ ...f, [key]: value }));
                setAssignmentPage(0);
                setEditing(null);
              }}
              clear={() => {
                setAllocationFilters(initialFilters);
                setAssignmentPage(0);
                setEditing(null);
              }}
            />
          </SimsSurface>
          {teamStats && (
            <TeamSummary
              stats={teamStats}
              areaLabel={
                allocationFilters.targetId
                  ? (options.areas.find(
                      ([id]) => id === allocationFilters.targetId,
                    )?.[1] ?? "Selected area")
                  : null
              }
            />
          )}
          <SimsSectionSurface className="card card-pad">
            <h2 ref={savedHeading} tabIndex={-1}>
              Allocations ({assigned.length.toLocaleString()})
            </h2>
            <p className={styles.subtle}>
              Planned areas for this event. Saving an allocation here does not
              assign event days.
            </p>
            {assigned.length ? (
              <div className={styles.scroll}>
                <SimsRecordsTable
                  className="tbl"
                  aria-label="Saved allocations"
                >
                  <thead>
                    <tr>
                      {savedColumns.map((label) =>
                        label === "Reviewed availability" &&
                        !canReviewAvailability ? null : (
                          <SortHeader
                            key={label}
                            label={label}
                            direction={
                              savedSort?.key === label
                                ? savedSort.direction
                                : undefined
                            }
                            onSort={() => {
                              setSavedSort(nextSort(savedSort, label));
                              setAssignmentPage(0);
                              setEditing(null);
                            }}
                          />
                        ),
                      )}
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {assigned
                      .slice(
                        ap * EOI_PEOPLE_PAGE_SIZE,
                        (ap + 1) * EOI_PEOPLE_PAGE_SIZE,
                      )
                      .map((a) => (
                        <Fragment key={a.id}>
                          <tr tabIndex={-1}>
                            <td>
                              <div className={styles.person}>
                                <ApplicantAvatar
                                  person={a}
                                  rosterMatch={candidateById.get(
                                    a.submission_id,
                                  )}
                                />
                                <div>
                                  <strong>{a.display_name}</strong>
                                  {!a.eligible && (
                                    <div>Review: no longer eligible</div>
                                  )}
                                </div>
                              </div>
                            </td>
                            <td>{sourceDisplayName(a)}</td>
                            <td>
                              <span
                                title={
                                  targetById.get(a.target_id)?.label ??
                                  a.target_label
                                }
                              >
                                {savedArea(a, targetById)}
                              </span>
                              <div>
                                <small>
                                  Role: {tourRoleLabel(host, a.role)}
                                </small>
                              </div>
                            </td>
                            {canReviewAvailability && (
                              <td>
                                <ReviewedAvailability
                                  dates={a.reviewed_availability}
                                  tourAvailable={a.reviewed_tour_available}
                                  comment={a.reviewed_comment}
                                />
                              </td>
                            )}
                            <td>{a.notes}</td>
                            <td>
                              {archived ? (
                                "Read-only"
                              ) : (
                                <div className={styles.actions}>
                                  <SimsActionButton
                                    className="btn btn-ghost btn-sm"
                                    disabled={!a.eligible || change.isPending}
                                    aria-expanded={editing?.id === a.id}
                                    onClick={(e) => {
                                      editTrigger.current = e.currentTarget;
                                      if (editing?.id === a.id) closeEdit();
                                      else setEditing(a);
                                    }}
                                  >
                                    Edit
                                  </SimsActionButton>
                                  <SimsActionButton
                                    className="btn btn-ghost btn-sm"
                                    disabled={change.isPending}
                                    onClick={() => setRemoving(a)}
                                  >
                                    Remove
                                  </SimsActionButton>
                                </div>
                              )}
                            </td>
                          </tr>
                          {!archived && editing?.id === a.id && (
                            <tr>
                              <td colSpan={canReviewAvailability ? 6 : 5}>
                                <SavedAllocationEditor
                                  key={editing.version}
                                  host={host}
                                  baseline={editing}
                                  latest={a}
                                  data={data}
                                  pending={change.isPending}
                                  update={change.mutateAsync}
                                  close={closeEdit}
                                  reload={() => setEditing(a)}
                                />
                              </td>
                            </tr>
                          )}
                        </Fragment>
                      ))}
                  </tbody>
                </SimsRecordsTable>
              </div>
            ) : (
              <p>
                {data.assignments.length
                  ? "No allocations match these filters."
                  : archived
                    ? "No allocations were saved for this event."
                    : "No allocations yet. Assign seva from the roster to see it here."}
              </p>
            )}
            <Pagination
              page={ap}
              pageSize={EOI_PEOPLE_PAGE_SIZE}
              total={assigned.length}
              onPage={(next) => {
                setEditing(null);
                setAssignmentPage(next);
              }}
            />
          </SimsSectionSurface>
        </Tabs.Panel>
      )}
      {canManageIdentities && data.event_id && !archived && matchingGuest && (
        <RosterGuestMatchDialog
          key={matchingGuest.id}
          host={host}
          guestId={matchingGuest.id}
          guestName={matchingGuest.name}
          onClose={closeGuestMatch}
        />
      )}
      {requestedAreaId && (
        <ConfirmDialog
          open
          onOpenChange={(open) => {
            if (!open) setRequestedAreaId("");
          }}
          title="Start a new area selection?"
          description={`Starting this search will clear your selection (${selected.length}) and reset roster filters. Saved allocations won't change.`}
          confirmLabel="Start new selection"
          onConfirm={() => startFindingPeople(requestedAreaId)}
        />
      )}
      {data.event_id && !archived && removing && (
        <ConfirmDialog
          open
          destructive
          pending={change.isPending}
          title="Remove this tour allocation?"
          description={`Remove ${removing.display_name} from the plan for ${removing.target_label}? Their EOI, other allocations and any event seva already saved will be kept.`}
          confirmLabel="Remove allocation"
          onOpenChange={(open) => {
            if (!open) setRemoving(null);
          }}
          onConfirm={async () => {
            await change.mutateAsync({
              action: "delete",
              id: removing.id,
              version: removing.version,
            });
            setEditing((prev) => (prev?.id === removing.id ? null : prev));
            feedback.success("Allocation removed");
          }}
        />
      )}
    </Tabs.Root>
  );
}
