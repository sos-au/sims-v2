import { useEffect, useMemo, useRef, useState } from "react";
import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import type { TourAllocationRole, TourHost } from "@/lib/tour-allocation";
import { AreaAssignDialog } from "./area-assign-dialog";
import {
  allocationAreaPath,
  allocationSubAreaName,
  allocationSubAreaOptions,
} from "./area-path";
import { FilterSelect } from "./filter-select";
import styles from "./area-board.module.css";

type Target = TourAllocationWorkspace["targets"][number];
type Placement = TourAllocationWorkspace["assignments"][number];
const lanes = [
  { key: "short", label: "Needs people" },
  { key: "full", label: "At target" },
  { key: "over", label: "Over target" },
] as const;

export function AreaBoard({
  host,
  targets,
  candidates,
  bySubmission,
  pending,
  onAssignPeople,
  onFindPeople,
  onViewTeam,
}: {
  host: TourHost;
  targets: Target[];
  candidates: TourAllocationWorkspace["candidates"];
  bySubmission: ReadonlyMap<string, readonly Placement[]>;
  pending: boolean;
  onAssignPeople: (
    targetId: string,
    ids: string[],
    role: TourAllocationRole,
    notes: string,
  ) => Promise<void>;
  onFindPeople: (targetId: string) => void;
  onViewTeam: (targetId: string) => void;
}) {
  const [subAreaId, setSubAreaId] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [focusAreaId, setFocusAreaId] = useState<string | null>(null);
  const board = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const subAreaOptions = useMemo(
    () => allocationSubAreaOptions(targets),
    [targets],
  );
  if (subAreaId && !subAreaOptions.some(([id]) => id === subAreaId))
    setSubAreaId("");
  const target = targets.find((area) => area.id === editingId);
  const available = useMemo(
    () =>
      !editingId
        ? []
        : candidates.filter(
            (person) =>
              !bySubmission
                .get(person.submission_id)
                ?.some((p) => p.target_id === editingId),
          ),
    [editingId, candidates, bySubmission],
  );
  if (editingId && !target) setEditingId(null);
  useEffect(() => {
    if (!focusAreaId || pending || editingId) return;
    const frame = requestAnimationFrame(() => {
      // Filling the last place moves the card into a new lane. Its old trigger
      // no longer exists, so find the same area rather than the next card.
      const card = Array.from(
        board.current?.querySelectorAll<HTMLElement>(
          "[data-coverage-target]",
        ) ?? [],
      ).find((node) => node.dataset.coverageTarget === focusAreaId);
      (
        card?.querySelector<HTMLElement>("button:not(:disabled)") ??
        card?.querySelector<HTMLElement>("h4") ??
        heading.current
      )?.focus({ preventScroll: true });
      setFocusAreaId(null);
    });
    return () => cancelAnimationFrame(frame);
  }, [focusAreaId, editingId, pending, targets]);
  function closePicker() {
    setFocusAreaId(editingId);
    setEditingId(null);
  }
  let open = 0;
  const groups: Record<(typeof lanes)[number]["key"], Target[]> = {
    short: [],
    full: [],
    over: [],
  };
  for (const target of targets) {
    if (subAreaId && target.id !== subAreaId) continue;
    const remaining = target.required_count - target.assigned_count;
    open += Math.max(remaining, 0);
    groups[remaining > 0 ? "short" : remaining < 0 ? "over" : "full"].push(
      target,
    );
  }
  return (
    <section
      ref={board}
      aria-label="Event area coverage"
      className={styles.board}
    >
      <header className={styles.heading}>
        <div>
          <h2 ref={heading} tabIndex={-1}>
            Area board
          </h2>
          <p>Saved placements against planned places for this event.</p>
        </div>
        {targets.length > 0 && (
          <div className={styles.tools}>
            <div className={styles.filter}>
              <FilterSelect
                label="Sub-area"
                value={subAreaId}
                onChange={(event) => setSubAreaId(event.target.value)}
              >
                <option value="">All sub-areas</option>
                {subAreaOptions.map(([id, label]) => (
                  <option key={id} value={id}>
                    {label}
                  </option>
                ))}
              </FilterSelect>
            </div>
            <dl className={styles.metric}>
              <dt>
                {subAreaId
                  ? "Places to fill in this sub-area"
                  : "Places to fill"}
              </dt>
              <dd>{open.toLocaleString()}</dd>
            </dl>
          </div>
        )}
      </header>
      {!targets.length ? (
        <p className="card card-pad">No planned areas for this event yet.</p>
      ) : (
        <div className={styles.columns}>
          {lanes.map(({ key, label }) => (
            <section
              key={key}
              aria-label={label}
              className={styles.lane}
              data-status={key}
            >
              <h3>
                {label}
                <span>{groups[key].length}</span>
              </h3>
              {groups[key].length ? (
                <ul>
                  {groups[key].map((t) => {
                    const { path } = allocationAreaPath(t.label);
                    const name = allocationSubAreaName(
                      t.label,
                      t.sub_area_name,
                    );
                    const parent = path.endsWith(" / " + name)
                      ? path.slice(0, -(name.length + 3))
                      : "";
                    const delta = t.required_count - t.assigned_count;
                    return (
                      <li key={t.id} data-coverage-target={t.id}>
                        <h4 tabIndex={-1}>{name}</h4>
                        {parent && <small>{parent}</small>}
                        <p>
                          <strong>
                            {t.assigned_count.toLocaleString()} /{" "}
                            {t.required_count.toLocaleString()}
                          </strong>{" "}
                          places allocated
                        </p>
                        {t.notes && (
                          <small className={styles.note}>
                            <strong>Note:</strong> {t.notes}
                          </small>
                        )}
                        <div className={styles.cardFoot}>
                          <span>
                            {delta > 0
                              ? `${delta.toLocaleString()} left`
                              : delta < 0
                                ? `${(-delta).toLocaleString()} over`
                                : "Target met"}
                          </span>
                          <div className={styles.cardActions}>
                            {delta > 0 && (
                              <SimsActionButton
                                type="button"
                                className="btn btn-primary btn-sm"
                                aria-label={`Assign people to ${path}`}
                                aria-haspopup="dialog"
                                disabled={pending}
                                onClick={() => setEditingId(t.id)}
                              >
                                Assign people
                              </SimsActionButton>
                            )}
                            {t.assigned_count > 0 && (
                              <SimsActionButton
                                type="button"
                                className="btn btn-ghost btn-sm"
                                aria-label={`View team for ${path}`}
                                onClick={() => onViewTeam(t.id)}
                              >
                                View team
                              </SimsActionButton>
                            )}
                          </div>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className={styles.empty}>
                  {subAreaId ? "No matching sub-areas" : "No areas"}
                </p>
              )}
            </section>
          ))}
        </div>
      )}
      {target && (
        <AreaAssignDialog
          key={target.id}
          host={host}
          target={target}
          candidates={available}
          pending={pending}
          onClose={closePicker}
          onUseRoster={() => {
            setEditingId(null);
            onFindPeople(target.id);
          }}
          onSave={async (ids, role, notes) => {
            await onAssignPeople(target.id, ids, role, notes);
            closePicker();
          }}
        />
      )}
    </section>
  );
}
