"use client";

import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { PlacementForm } from "./placement-form";
import { Pagination } from "@/components/pagination";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import { feedback } from "@/lib/feedback";
import type { TourHost } from "@/lib/tour-allocation";
import { useChangeTourAllocation } from "@/lib/tour-allocation-api";
import {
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
  canPlanDemand,
  canOpenProfile,
}: {
  host: TourHost;
  data: TourAllocationWorkspace;
  canPlanDemand: boolean;
  canOpenProfile?: (centreId: string) => boolean;
}) {
  const [filters, setFilters] = useState<Filters>(initialFilters);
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
  const archived = data.events.some(
    (e) => e.id === data.event_id && e.archived,
  );
  const reset = () => {
    setDirectId(null);
    setSelected([]);
    setEditing(null);
    setPeoplePage(0);
    setAssignmentPage(0);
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
  const people = useMemo(
    () =>
      data.candidates.filter((c) =>
        matchesApplicant(c, filters, bySubmission.get(c.submission_id) ?? []),
      ),
    [data.candidates, filters, bySubmission],
  );
  const candidateById = useMemo(
    () => new Map(data.candidates.map((c) => [c.submission_id, c])),
    [data.candidates],
  );
  // Placement history also includes people whose EOI is no longer eligible.
  // Keep them reviewable with name/centre filters even when not in candidates.
  const term = filters.term.trim().toLowerCase();
  const assigned = data.assignments.filter(
    (a) =>
      (!filters.centre || sourceKey(a) === filters.centre) &&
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
  const save = async (target_id: string, notes: string) => {
    const body = { target_id, notes };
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
    <div className={styles.section}>
      <div className={`card rotation-board ${styles.filterPanel}`}>
        <ReviewFilters
          filters={filters}
          options={options}
          archived={archived}
          update={(k, v) => {
            reset();
            setFilters((f) => {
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
      {!archived && (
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
              No planned places for this event. Add demand to enable allocation.
            </p>
          )}
          {!data.event_id && people.length > 0 && (
            <p role="note">Choose a Master Tour event above to select EOIs.</p>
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
                    <th scope="col">Tour placement</th>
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
                ? `No eligible EOIs from ${source.label} are in the synced roster. Check EOI feed details below for source coverage.`
                : data.candidates.length === 0
                  ? "No eligible EOIs are in the synced roster. Check EOI feed details below for source coverage."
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
      )}
      {data.event_id && (
        <details className="card card-pad">
          <summary>Planned places · {data.targets.length} seva areas</summary>
          {data.targets.length ? (
            <div className={styles.scroll}>
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Seva area</th>
                    <th>Planned</th>
                    <th>Assigned</th>
                    <th>Remaining</th>
                  </tr>
                </thead>
                <tbody>
                  {data.targets.map((t) => (
                    <tr key={t.id}>
                      <td>{t.label}</td>
                      <td>{t.required_count}</td>
                      <td>{t.assigned_count}</td>
                      <td>
                        {Math.max(0, t.required_count - t.assigned_count)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p>
              No planned places yet. Add demand for this event before assigning
              seva.
            </p>
          )}
          {canPlanDemand && !archived && data.targets.length > 0 && (
            <Link className="btn btn-ghost btn-sm" href="/allocation">
              Open demand planning
            </Link>
          )}
        </details>
      )}
      {data.event_id && !archived && !data.targets.length && canPlanDemand && (
        <div className="card card-pad">
          <Link className="btn btn-ghost btn-sm" href="/allocation">
            Set up planned places in demand planning
          </Link>
        </div>
      )}
      {data.event_id && (
        <section className="card card-pad">
          <h2>Placements ({assigned.length})</h2>
          <p className={styles.subtle}>
            Saved placements for this event. Search people or choose a source
            centre to narrow this list.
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
              <table className="tbl">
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
                        <b>{a.display_name}</b>
                        {!a.eligible && <div>Review: no longer eligible</div>}
                      </td>
                      <td>{sourceDisplayName(a)}</td>
                      <td>
                        {targetById.get(a.target_id)?.label ?? a.target_label}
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
            <p>No placements match this view.</p>
          )}
          <Pagination
            page={ap}
            pageSize={SIZE}
            total={assigned.length}
            onPage={setAssignmentPage}
          />
        </section>
      )}
      {data.event_id && !archived && removing && (
        <ConfirmDialog
          open
          destructive
          pending={change.isPending}
          title="Remove this tour placement?"
          description={`${removing.display_name} will no longer be assigned to ${removing.target_label} for this event. Their EOI and other placements will be kept.`}
          confirmLabel="Remove placement"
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
            feedback.success("Placement removed");
          }}
        />
      )}
    </div>
  );
}
