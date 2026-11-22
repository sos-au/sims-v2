"use client";

import { useState } from "react";
import Link from "next/link";
import { Field, inputStyle } from "@/components/primitives";
import { Pagination } from "@/components/pagination";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import { feedback } from "@/lib/feedback";
import type { TourHost } from "@/lib/tour-allocation";
import { useChangeTourAllocation } from "@/lib/tour-allocation-api";
import { lastTourSevaView, sevaPath } from "@/lib/tour-eoi";
import styles from "./workspace.module.css";

type Placement = TourAllocationWorkspace["assignments"][number];
type Target = TourAllocationWorkspace["targets"][number];
type Kind = "primary" | "secondary";
const SIZE = 25;
const LIMIT = 100;
export function AllocationRoster({
  host,
  data,
  canPlanDemand,
}: {
  host: TourHost;
  data: TourAllocationWorkspace;
  canPlanDemand: boolean;
}) {
  const [term, setTerm] = useState("");
  const [centre, setCentre] = useState("");
  const [availableOnly, setAvailableOnly] = useState(false);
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
    setSelected([]);
    setEditing(null);
    setPeoplePage(0);
    setAssignmentPage(0);
  };
  const nameMatch = (...values: (string | null | undefined)[]) =>
    values.some((v) => v?.toLowerCase().includes(term.trim().toLowerCase()));
  const centres = [
    ...new Set(
      [...data.candidates, ...data.assignments].map(
        (row) => row.source_centre_name,
      ),
    ),
  ].sort();
  const primary = new Set(
    data.assignments
      .filter((a) => a.kind === "primary")
      .map((a) => a.submission_id),
  );
  const people = data.candidates.filter(
    (c) =>
      (!centre || c.source_centre_name === centre) &&
      (!availableOnly || !primary.has(c.submission_id)) &&
      nameMatch(c.display_name, c.external_reference_id),
  );
  const referenceByEoi = new Map(
    data.candidates.map((c) => [c.submission_id, c.external_reference_id]),
  );
  const assigned = data.assignments.filter(
    (a) =>
      (!centre || a.source_centre_name === centre) &&
      nameMatch(a.display_name, referenceByEoi.get(a.submission_id)),
  );
  const page = (n: number, count: number) =>
    Math.min(n, Math.max(0, Math.ceil(count / SIZE) - 1));
  const p = page(peoplePage, people.length),
    ap = page(assignmentPage, assigned.length);
  const allowedIds = new Set(people.map((c) => c.submission_id));
  const picked = selected.filter((id) => allowedIds.has(id));
  const targetById = new Map(data.targets.map((t) => [t.id, t]));
  const save = async (target_id: string, kind: Kind, notes: string) => {
    const body = { target_id, kind, notes };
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
      else if (picked.length)
        await change.mutateAsync({
          action: "bulk",
          body: { ...body, submission_ids: picked },
        });
      else return;
      feedback.success(editing ? "Placement updated" : "Seva allocated");
      setEditing(null);
      setSelected([]);
    } catch (err) {
      feedback.errorFrom(err, {
        title: "Allocation not saved",
        description: "Review the current places and try again.",
      });
      setEditing(null);
    }
  };
  return (
    <div className={styles.section}>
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
      <div className="card card-pad">
        <div className={styles.controls}>
          <Field label="Search people">
            <input
              style={inputStyle}
              type="search"
              placeholder="Name or EOI reference"
              value={term}
              onChange={(e) => {
                reset();
                setTerm(e.target.value);
              }}
            />
          </Field>
          <Field label="Source centre">
            <select
              style={inputStyle}
              value={centre}
              onChange={(e) => {
                reset();
                setCentre(e.target.value);
              }}
            >
              <option value="">All contributing centres</option>
              {centres.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </Field>
        </div>
      </div>
      {!archived && (
        <section className="card card-pad">
          <h2>Eligible EOIs ({people.length})</h2>
          <p className={styles.subtle}>
            People available for all or part of this tour can be allocated from
            their EOI, with or without a local SIMS record.
          </p>
          <label>
            <input
              type="checkbox"
              checked={availableOnly}
              onChange={(e) => {
                reset();
                setAvailableOnly(e.target.checked);
              }}
            />{" "}
            Without a primary placement
          </label>
          {data.event_id && !data.targets.length && (
            <p role="note">
              No planned places for this event. Add demand to enable allocation.
            </p>
          )}
          {picked.length > 0 && !editing && (
            <PlacementForm
              targets={data.targets}
              count={picked.length}
              pending={change.isPending}
              placements={data.assignments.filter((a) =>
                picked.includes(a.submission_id),
              )}
              onSave={save}
              onCancel={() => setSelected([])}
            />
          )}
          {people.length ? (
            <div className={styles.scroll}>
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Select</th>
                    <th>Applicant</th>
                    <th>Source centre</th>
                    <th>Availability</th>
                    <th>Primary placement</th>
                  </tr>
                </thead>
                <tbody>
                  {people.slice(p * SIZE, (p + 1) * SIZE).map((c) => (
                    <tr key={c.submission_id}>
                      <td>
                        <input
                          type="checkbox"
                          aria-label={`Select ${c.display_name}`}
                          checked={picked.includes(c.submission_id)}
                          disabled={
                            !data.event_id ||
                            !data.targets.length ||
                            change.isPending ||
                            (picked.length >= LIMIT &&
                              !picked.includes(c.submission_id))
                          }
                          onChange={(e) => {
                            setEditing(null);
                            setSelected(
                              e.target.checked
                                ? [...picked, c.submission_id]
                                : picked.filter((s) => s !== c.submission_id),
                            );
                          }}
                        />
                      </td>
                      <td>
                        <b>{c.display_name}</b>
                        <div className="muted">
                          {c.identity_mode === "guest"
                            ? "Guest EOI"
                            : "Verified EOI"}
                          {c.external_reference_id &&
                            ` · ${c.external_reference_id}`}
                        </div>
                        {!c.sevadar_id ? (
                          <span className={styles.subtle}>
                            No local SIMS match · attendance and seva history
                            unavailable
                          </span>
                        ) : (
                          <details className={styles.subtle}>
                            <summary>Seva history</summary>
                            <p>
                              Attendance (last 12 months):{" "}
                              {c.attendance_12m ?? "Unavailable"}
                            </p>
                            <p>
                              Current seva:{" "}
                              {(c.existing_seva ?? [])
                                .map((s) => sevaPath(s))
                                .join("; ") || "None recorded"}
                            </p>
                            <p>
                              Previous tour:{" "}
                              {c.last_tour_seva
                                ? lastTourSevaView(c.last_tour_seva).title
                                : "None recorded"}
                            </p>
                          </details>
                        )}
                      </td>
                      <td>{c.source_centre_name}</td>
                      <td>
                        {c.availability === "yes" ? "All dates" : "Partial"}
                        {!!c.unavailable_dates?.length && (
                          <div className="muted">
                            Unavailable: {c.unavailable_dates.join(", ")}
                          </div>
                        )}
                      </td>
                      <td>
                        {primary.has(c.submission_id)
                          ? "Assigned"
                          : "Unassigned"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p>No eligible EOIs match this view.</p>
          )}
          <Pagination
            page={p}
            pageSize={SIZE}
            total={people.length}
            onPage={setPeoplePage}
          />
        </section>
      )}
      {data.event_id && (
        <section className="card card-pad">
          <h2>Placements ({assigned.length})</h2>
          {!archived && editing && (
            <PlacementForm
              key={editing.id}
              current={editing}
              count={1}
              targets={data.targets}
              pending={change.isPending}
              placements={data.assignments.filter(
                (a) =>
                  a.submission_id === editing.submission_id &&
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
                    <th>Placement</th>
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
                      <td>{a.source_centre_name}</td>
                      <td>
                        {targetById.get(a.target_id)?.label ?? a.target_label}
                      </td>
                      <td>{a.kind === "primary" ? "Primary" : "Secondary"}</td>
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
          {!archived && removing && (
            <ConfirmDialog
              open
              destructive
              pending={change.isPending}
              title="Remove this tour placement?"
              description={`${removing.display_name} will no longer be assigned to ${removing.target_label} for this event. Their EOI will be kept.`}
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
                setEditing(null);
                feedback.success("Placement removed");
              }}
            />
          )}
        </section>
      )}
    </div>
  );
}

function PlacementForm({
  targets,
  count,
  current,
  placements,
  pending,
  onSave,
  onCancel,
}: {
  targets: Target[];
  count: number;
  current?: Placement;
  placements: Placement[];
  pending: boolean;
  onSave: (target: string, kind: Kind, notes: string) => Promise<void>;
  onCancel: () => void;
}) {
  const [target, setTarget] = useState(current?.target_id ?? "");
  const [kind, setKind] = useState<Kind>(current?.kind ?? "primary");
  const [notes, setNotes] = useState(current?.notes ?? "");
  const occupied = placements.some((a) => a.kind === kind);
  const remaining = (t: Target) =>
    t.required_count - t.assigned_count + (current?.target_id === t.id ? 1 : 0);
  const usable = (t: Target) =>
    remaining(t) >= count && !placements.some((a) => a.target_id === t.id);
  return (
    <form
      className={styles.editor}
      onSubmit={(e) => {
        e.preventDefault();
        if (
          !pending &&
          !occupied &&
          targets.some((t) => t.id === target && usable(t))
        )
          void onSave(target, kind, notes);
      }}
    >
      <b>
        {current
          ? `Edit placement for ${current.display_name}`
          : `Assign seva to ${count} selected`}
      </b>
      <div className={styles.controls}>
        <Field label="Placement type">
          <select
            aria-label="Placement type"
            style={inputStyle}
            value={kind}
            onChange={(e) => setKind(e.target.value as Kind)}
          >
            <option value="primary">Primary</option>
            <option value="secondary">Secondary</option>
          </select>
        </Field>
        <Field label="Seva area">
          <select
            aria-label="Seva area"
            required
            style={inputStyle}
            value={target}
            onChange={(e) => setTarget(e.target.value)}
          >
            <option value="">Choose an area</option>
            {targets.map((t) => (
              <option key={t.id} value={t.id} disabled={!usable(t)}>
                {t.label} · {Math.max(0, remaining(t))} available
              </option>
            ))}
          </select>
        </Field>
      </div>
      <Field label="Allocation notes (optional)">
        <input
          style={inputStyle}
          maxLength={500}
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
        />
      </Field>
      {occupied && (
        <p role="status">
          A selected applicant already has a {kind} placement. Edit that
          placement or choose a different type.
        </p>
      )}
      <div className={styles.actions}>
        <button
          type="submit"
          className="btn btn-primary"
          disabled={
            pending ||
            occupied ||
            !targets.some((t) => t.id === target && usable(t))
          }
        >
          {pending ? "Saving…" : current ? "Save changes" : "Assign seva"}
        </button>
        <button
          type="button"
          className="btn btn-ghost"
          disabled={pending}
          onClick={onCancel}
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
