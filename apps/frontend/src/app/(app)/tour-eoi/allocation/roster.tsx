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
import { EventSeva } from "./event-seva";
import { Pagination } from "@/components/pagination";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import { feedback } from "@/lib/feedback";
import {
  tourRoleLabel,
  type TourAllocationRole,
  type TourHost,
} from "@/lib/tour-allocation";
import { useChangeTourAllocation } from "@/lib/tour-allocation-api";
import {
  ageFilterFor,
  initialFilters,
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
const LIMIT = 100;
export function AllocationRoster({
  host,
  data,
  accessKey,
  canPlanDemand,
  canOpenProfile,
  rosterTools,
}: {
  host: TourHost;
  data: TourAllocationWorkspace;
  accessKey: string;
  canPlanDemand: boolean;
  canOpenProfile?: (centreId: string) => boolean;
  rosterTools?: ReactNode;
}) {
  const [filters, setFilters] = useState<Filters>(initialFilters);
  const [allocationFilters, setAllocationFilters] = useState(initialFilters);
  const [tab, setTab] = useState<"roster" | "allocations">("roster");
  const [directId, setDirectId] = useState<string | null>(null);
  const assignHeading = useRef<HTMLHeadingElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (directId) assignHeading.current?.focus();
  }, [directId]);
  const [peoplePage, setPeoplePage] = useState(0);
  const [assignmentPage, setAssignmentPage] = useState(0);
  const [selected, setSelected] = useState<string[]>([]);
  const [editing, setEditing] = useState<Placement | null>(null);
  const [removing, setRemoving] = useState<Placement | null>(null);
  const change = useChangeTourAllocation(host, data.event_id ?? "");
  const event = data.events.find((e) => e.id === data.event_id);
  const archived = event?.archived ?? false;
  const activeTab = archived ? "allocations" : tab;
  const reset = () => {
    setDirectId(null);
    setSelected([]);
    setEditing(null);
    setPeoplePage(0);
  };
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
  const allowedIds = new Set(people.map((c) => c.submission_id));
  const picked = selected.filter((id) => allowedIds.has(id));
  const pickedIds = new Set(picked);
  const allPicked = people.length > 0 && picked.length === people.length;
  const pagePeople = people.slice(p * SIZE, (p + 1) * SIZE);
  const selectionDisabled =
    !data.event_id || !data.targets.length || change.isPending;
  const targetById = new Map(data.targets.map((t) => [t.id, t]));
  const save = async (
    target_id: string,
    notes: string,
    role: TourAllocationRole,
  ) => {
    const body = { target_id, notes, role };
    try {
      if (editing)
        await change.mutateAsync({
          action: "update",
          id: editing.id,
          body: { ...body, version: editing.version },
        });
      else if (picked.length === 1)
        await change.mutateAsync({
          action: "create",
          body: { ...body, submission_id: picked[0] },
        });
      else if (picked.length > 1 && picked.length <= LIMIT)
        await change.mutateAsync({
          action: "bulk",
          body: { ...body, submission_ids: picked },
        });
      else return;
      const area = targetById.get(target_id)?.label ?? "seva area";
      const who =
        editing?.display_name ??
        (picked.length === 1
          ? (candidateById.get(picked[0])?.display_name ?? "1 person")
          : `${picked.length} people`);
      feedback.success(`${who} assigned to ${area}`);
      setEditing(null);
      setDirectId(null);
      setSelected([]);
    } catch (err) {
      feedback.errorFrom(err, {
        title: "Allocation not saved",
        description: "Review the current places and try again.",
      });
      setEditing(null);
    }
  };
  function checkPerson(id: string, checked: boolean) {
    setEditing(null);
    setDirectId(null);
    setSelected(checked ? [...picked, id] : picked.filter((s) => s !== id));
  }
  function assignPerson(id: string) {
    if (directId === id) {
      setDirectId(null);
      setSelected([]);
      return;
    }
    returnFocus.current =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    setEditing(null);
    setSelected([id]);
    setDirectId(id);
  }
  const editor =
    picked.length > 0 && picked.length <= LIMIT && !editing ? (
      <PlacementForm
        key={directId ?? "bulk"}
        personName={
          directId && picked.length === 1
            ? candidateById.get(directId)?.display_name
            : undefined
        }
        headingRef={assignHeading}
        targets={data.targets}
        count={picked.length}
        pending={change.isPending}
        placements={picked.flatMap((id) => bySubmission.get(id) ?? [])}
        onSave={save}
        onCancel={() => {
          if (directId) returnFocus.current?.focus();
          setDirectId(null);
          setSelected([]);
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
        setEditing(null);
        setRemoving(null);
        setSelected([]);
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
              filters={filters}
              options={options}
              allocationsView={false}
              update={(k, v) => {
                reset();
                setFilters((f) => {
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
                reset();
                setFilters(initialFilters);
              }}
            />
          </div>
          <section
            aria-label="Allocation workspace"
            className={`card rotation-board ${styles.workspace}`}
          >
            <header className={styles.rosterHead}>
              <div>
                <h2>Allocation roster</h2>
                <span className={styles.subtle} role="status">
                  {people.length.toLocaleString()} eligible{" "}
                  {people.length === 1 ? "person" : "people"}
                  {people.length !== data.candidates.length
                    ? ` of ${data.candidates.length.toLocaleString()}`
                    : ""}
                </span>
              </div>
            </header>
            {people.length > 0 && (
              <div className={styles.selectBand}>
                <label className={styles.actions}>
                  <input
                    type="checkbox"
                    aria-label="Select all matching EOIs"
                    checked={allPicked}
                    ref={(box) => {
                      if (box)
                        box.indeterminate = !allPicked && picked.length > 0;
                    }}
                    disabled={selectionDisabled}
                    onChange={(e) => {
                      setEditing(null);
                      setDirectId(null);
                      setSelected(e.target.checked ? [...allowedIds] : []);
                    }}
                  />
                  Select all
                </label>
                <span className={styles.subtle}>
                  {picked.length
                    ? `${picked.length.toLocaleString()} selected`
                    : "Select people for a bulk assignment"}
                </span>
              </div>
            )}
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
            {picked.length > LIMIT && (
              <div className={styles.actions}>
                <p role="status">
                  {picked.length} selected. Assign up to {LIMIT} EOIs at a time.
                </p>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  disabled={selectionDisabled}
                  onClick={() =>
                    setSelected(pagePeople.map((c) => c.submission_id))
                  }
                >
                  Select this page instead
                </button>
              </div>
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
                      <th scope="col">Attendance (last 12 months)</th>
                      <th scope="col">Availability</th>
                      <th scope="col">Current seva</th>
                      <th scope="col">Last Master Tour seva</th>
                      <th scope="col">Tour allocation</th>
                    </tr>
                  </thead>
                  <tbody>
                    {pagePeople.map((c) => (
                      <Fragment key={c.submission_id}>
                        <ReviewRow
                          candidate={c}
                          placements={bySubmission.get(c.submission_id) ?? []}
                          checked={pickedIds.has(c.submission_id)}
                          disabled={selectionDisabled}
                          onCheck={(checked) =>
                            checkPerson(c.submission_id, checked)
                          }
                          onAssign={() => assignPerson(c.submission_id)}
                          onRemove={data.event_id ? setRemoving : undefined}
                          removalPending={change.isPending}
                          expanded={!!editor && directId === c.submission_id}
                          profileHref={
                            c.sevadar_id &&
                            data.event_id &&
                            canOpenProfile?.(c.source_centre_id)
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
                  if (directId) {
                    setDirectId(null);
                    setSelected([]);
                  }
                }}
              />
            </div>
          </section>
        </Tabs.Panel>
      )}
      {data.event_id && (
        <Tabs.Panel value="allocations" className={styles.tabPanel}>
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
            {!archived && editing && (
              <PlacementForm
                key={editing.id}
                current={editing}
                count={1}
                targets={data.targets}
                pending={change.isPending}
                placements={data.assignments.filter(
                  (a) =>
                    (a.submission_id === editing.submission_id ||
                      (!!editing.sevadar_id &&
                        a.sevadar_id === editing.sevadar_id)) &&
                    a.id !== editing.id,
                )}
                onSave={save}
                onCancel={() => setEditing(null)}
              />
            )}
            {assigned.length ? (
              <div className={styles.scroll}>
                <table className="tbl" aria-label="Saved allocations">
                  <thead>
                    <tr>
                      <th>Applicant</th>
                      <th>Source centre</th>
                      <th>Seva area</th>
                      <th>Notes</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {assigned.slice(ap * SIZE, (ap + 1) * SIZE).map((a) => (
                      <tr key={a.id}>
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
                          {targetById.get(a.target_id)?.label ?? a.target_label}
                          <div>
                            <small>Role: {tourRoleLabel(a.role)}</small>
                          </div>
                        </td>
                        <td>{a.notes}</td>
                        <td>
                          {archived ? (
                            "Read-only"
                          ) : (
                            <div className={styles.actions}>
                              <button
                                className="btn btn-ghost btn-sm"
                                disabled={!a.eligible || change.isPending}
                                onClick={() => {
                                  setSelected([]);
                                  setDirectId(null);
                                  setEditing(a);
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
              onPage={setAssignmentPage}
            />
          </section>
        </Tabs.Panel>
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
