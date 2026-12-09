"use client";

import {
  Fragment,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Tabs } from "@base-ui/react/tabs";
import Link from "next/link";
import { ApplicantAvatar } from "./applicant-avatar";
import { PlacementForm } from "./placement-form";
import { BulkDeallocation } from "./bulk-deallocation";
import {
  AllocationSpreadsheet,
  ReviewedAvailability,
} from "./allocation-spreadsheet";
import { RosterSelection, SELECTION_LIMIT } from "./roster-selection";
import { SavedAllocationEditor } from "./saved-allocation-editor";
import { EventSeva } from "./event-seva";
import { RosterGuestMatchDialog } from "./guests";
import { Pagination } from "@/components/pagination";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import { feedback } from "@/lib/feedback";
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
  lastTourSevaLabel,
  matchesApplicant,
  reviewOptions,
  sourceDisplayName,
  sourceKey,
  ReviewFilters,
  ReviewRow,
  type Filters,
} from "./roster-review";
import styles from "./workspace.module.css";

type Placement = TourAllocationWorkspace["assignments"][number];
const SIZE = 25;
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
  const [tab, setTab] = useState<"roster" | "allocations">("roster");
  const [matchingGuest, setMatchingGuest] = useState<{
    id: string;
    name: string;
  } | null>(null);
  const matchTrigger = useRef<HTMLButtonElement>(null);
  const rosterHeading = useRef<HTMLHeadingElement>(null);
  function closeGuestMatch() {
    setMatchingGuest(null);
    requestAnimationFrame(() => {
      const button = matchTrigger.current;
      (button?.isConnected ? button : rosterHeading.current)?.focus();
    });
  }
  const [directId, setDirectId] = useState<string | null>(null);
  const [bulkOpen, setBulkOpen] = useState(false);
  const assignHeading = useRef<HTMLHeadingElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (directId || bulkOpen) assignHeading.current?.focus();
  }, [directId, bulkOpen]);
  const [peoplePage, setPeoplePage] = useState(0);
  const [assignmentPage, setAssignmentPage] = useState(0);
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
  const event = data.events.find((e) => e.id === data.event_id);
  const archived = event?.archived ?? false;
  const activeTab = archived ? "allocations" : tab;
  const canReviewAvailability = data.can_review_availability === true;
  const resetRosterPage = () => {
    setDirectId(null);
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
  const people = useMemo(() => {
    const matchesAge = ageFilterFor(filters);
    return data.candidates.filter((c) =>
      matchesApplicant(
        c,
        filters,
        bySubmission.get(c.submission_id) ?? [],
        matchesAge,
      ),
    );
  }, [data.candidates, filters, bySubmission]);
  const candidateById = useMemo(
    () => new Map(data.candidates.map((c) => [c.submission_id, c])),
    [data.candidates],
  );
  // Placement history also includes people whose EOI is no longer eligible.
  // Keep them reviewable with name/centre filters even when not in candidates.
  const term = allocationFilters.term.trim().toLowerCase();
  const assigned = data.assignments.filter(
    (a) =>
      (!allocationFilters.centre ||
        sourceKey(a) === allocationFilters.centre) &&
      (!term ||
        [
          a.display_name,
          a.sevadar_id,
          candidateById.get(a.submission_id)?.external_reference_id,
        ].some((v) => v?.toLowerCase().includes(term))),
  );
  const page = (n: number, count: number) =>
    Math.min(n, Math.max(0, Math.ceil(count / SIZE) - 1));
  const p = page(peoplePage, people.length),
    ap = page(assignmentPage, assigned.length);
  const matchingIds = people.map((c) => c.submission_id);
  const pickedIds = new Set(selected);
  const hiddenCount =
    selected.length - matchingIds.filter((id) => pickedIds.has(id)).length;
  const pagePeople = people.slice(p * SIZE, (p + 1) * SIZE);
  const canAssign = !!event && !archived && data.targets.length > 0;
  const selectionDisabled = !canAssign || change.isPending || attendancePending;
  // Filter changes preserve the basket; losing roster eligibility does not.
  // Review an updated basket explicitly if the server removes someone mid-edit.
  const eligibleSelection = selected.filter((id) => candidateById.has(id));
  if (eligibleSelection.length < selected.length) {
    setSelected(eligibleSelection);
    setBulkOpen(false);
  }
  if (bulkOpen && !canAssign) setBulkOpen(false);
  if (directId && (!canAssign || !candidateById.has(directId)))
    setDirectId(null);
  const picked = directId ? [directId] : bulkOpen ? selected : [];
  const targetById = new Map(data.targets.map((t) => [t.id, t]));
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
      setDirectId(null);
      if (!directId) {
        setBulkOpen(false);
        setSelected([]);
      }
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
  function assignPerson(id: string, button: HTMLButtonElement) {
    if (selectionDisabled) return;
    if (directId === id) {
      setDirectId(null);
      return;
    }
    returnFocus.current = button;
    setBulkOpen(false);
    setDirectId(id);
  }
  const editor =
    canAssign && picked.length > 0 && picked.length <= SELECTION_LIMIT ? (
      <PlacementForm
        key={directId ?? "bulk"}
        host={host}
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
        onCancel={() => {
          returnFocus.current?.focus();
          setDirectId(null);
          setBulkOpen(false);
        }}
      />
    ) : null;
  return (
    <Tabs.Root
      className={styles.section}
      value={activeTab}
      onValueChange={(value) => {
        if (value !== "roster" && value !== "allocations") return;
        setTab(value);
        setMatchingGuest(null);
        setEditing(null);
        setRemoving(null);
        setBulkOpen(false);
        setDirectId(null);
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
        </Tabs.List>
      )}
      {!archived && (
        <Tabs.Panel value="roster" className={styles.tabPanel}>
          {rosterTools}
          <div className={`card rotation-board ${styles.filterPanel}`}>
            <ReviewFilters
              attendanceWindow={attendanceWindow}
              onAttendanceWindow={applyAttendanceWindow}
              filters={filters}
              options={options}
              allocationsView={false}
              update={(k, v) => {
                resetRosterPage();
                setFilters((f) => {
                  if (k === "current")
                    return { ...f, current: v, currentSubArea: "" };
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
          </div>
          {attendancePending && (
            <p role="status">Updating attendance for the selected period…</p>
          )}
          <section
            hidden={attendancePending}
            aria-label="Allocation workspace"
            className={`card rotation-board ${styles.workspace}`}
          >
            <header className={styles.rosterHead}>
              <div>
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
            </header>
            <RosterSelection
              matchingIds={matchingIds}
              pageIds={pagePeople.map((c) => c.submission_id)}
              selected={pickedIds}
              hiddenCount={hiddenCount}
              disabled={selectionDisabled}
              pending={change.isPending}
              open={bulkOpen}
              onSelect={selectPeople}
              deallocate={
                selected.length > 1 && !archived ? (
                  <BulkDeallocation
                    key={data.event_id}
                    selected={selected}
                    bySubmission={bySubmission}
                    pending={change.isPending}
                    hidden={hiddenCount}
                    onRemove={async (body) => {
                      await change.mutateAsync({ action: "bulk-delete", body });
                      setSelected([]);
                      setDirectId(null);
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
                returnFocus.current = button;
                setDirectId(null);
                setBulkOpen((open) => !open);
              }}
            />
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
            {!directId && editor}
            {people.length ? (
              <div className={styles.reviewContainer}>
                <table
                  className={styles.reviewTable}
                  aria-label="Eligible EOI roster"
                >
                  <thead>
                    <tr>
                      <th scope="col">
                        <span className="sr-only">Selection</span>
                      </th>
                      <th scope="col">Applicant</th>
                      <th scope="col">{attendanceLabel}</th>
                      <th scope="col">Availability</th>
                      <th scope="col">Current seva</th>
                      <th
                        scope="col"
                        title="Areas served in the two calendar years before this event"
                      >
                        {lastTourSevaLabel}
                      </th>
                      <th scope="col">Tour allocation</th>
                    </tr>
                  </thead>
                  <tbody>
                    {pagePeople.map((c) => (
                      <Fragment key={c.submission_id}>
                        <ReviewRow
                          host={host}
                          attendanceLabel={attendanceLabel}
                          candidate={c}
                          placements={bySubmission.get(c.submission_id) ?? []}
                          checked={pickedIds.has(c.submission_id)}
                          disabled={selectionDisabled}
                          selectionAtLimit={pickedIds.size >= SELECTION_LIMIT}
                          onCheck={(checked) =>
                            selectPeople([c.submission_id], checked)
                          }
                          onAssign={(button) =>
                            assignPerson(c.submission_id, button)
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
                          onRemove={data.event_id ? setRemoving : undefined}
                          removalPending={change.isPending}
                          expanded={!!editor && directId === c.submission_id}
                          profileHref={
                            c.sevadar_id &&
                            data.event_id &&
                            c.profile_centre_id &&
                            canOpenProfile?.(c.profile_centre_id)
                              ? `/sevadars/${encodeURIComponent(c.sevadar_id)}?from=${encodeURIComponent(`/tour-eoi/allocation/${host}/${data.event_id}`)}&fromLabel=Tour%20allocation`
                              : undefined
                          }
                        />
                        {directId === c.submission_id && editor && (
                          <tr className={styles.editorRow}>
                            <td colSpan={7}>{editor}</td>
                          </tr>
                        )}
                      </Fragment>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p>
                {source?.eligible === 0
                  ? `No eligible EOIs from ${source.label} are in the synced roster.`
                  : data.candidates.length === 0
                    ? "No eligible EOIs are in the synced roster."
                    : `No eligible EOIs${source ? " from " + source.label : ""} match these filters. Clear filters to see the full roster.`}
              </p>
            )}
            <div className={styles.paging}>
              <Pagination
                page={p}
                pageSize={SIZE}
                total={people.length}
                onPage={(next) => {
                  setPeoplePage(next);
                  setDirectId(null);
                }}
              />
            </div>
          </section>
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
          <div className={`card rotation-board ${styles.filterPanel}`}>
            <ReviewFilters
              filters={allocationFilters}
              options={options}
              allocationsView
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
          </div>
          <section className="card card-pad">
            <h2>Allocations ({assigned.length.toLocaleString()})</h2>
            <p className={styles.subtle}>
              Planned areas for this event. Saving an allocation here does not
              assign event days.
            </p>
            {assigned.length ? (
              <div className={styles.scroll}>
                <table className="tbl" aria-label="Saved allocations">
                  <thead>
                    <tr>
                      <th>Applicant</th>
                      <th>Source centre</th>
                      <th>Seva area</th>
                      {canReviewAvailability && <th>Reviewed availability</th>}
                      <th>Notes</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {assigned.slice(ap * SIZE, (ap + 1) * SIZE).map((a) => (
                      <Fragment key={a.id}>
                        <tr tabIndex={-1}>
                          <td>
                            <div className={styles.person}>
                              <ApplicantAvatar
                                person={a}
                                rosterMatch={candidateById.get(a.submission_id)}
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
                            {targetById.get(a.target_id)?.label ??
                              a.target_label}
                            <div>
                              <small>Role: {tourRoleLabel(host, a.role)}</small>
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
                                <button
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
                                </button>
                                <button
                                  className="btn btn-ghost btn-sm"
                                  disabled={change.isPending}
                                  onClick={() => setRemoving(a)}
                                >
                                  Remove
                                </button>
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
                </table>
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
              pageSize={SIZE}
              total={assigned.length}
              onPage={(next) => {
                setEditing(null);
                setAssignmentPage(next);
              }}
            />
          </section>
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
