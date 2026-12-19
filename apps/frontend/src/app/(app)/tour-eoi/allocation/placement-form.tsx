"use client";

import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import { useEffect, useId, useMemo, useRef, useState, type Ref } from "react";
import { Combobox } from "@base-ui/react/combobox";
import { Icon } from "@/components/icon";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { allocationDemand } from "./allocation-demand";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import {
  tourRolesForHost,
  type TourAllocationRole,
  type TourHost,
} from "@/lib/tour-allocation";
import styles from "./placement-editor.module.css";
import { allocationAreaPath, allocationSubAreaName } from "./area-path";
import { computeAreaGenderProjection } from "./team-breakdown";

type Placement = TourAllocationWorkspace["assignments"][number];
type Target = TourAllocationWorkspace["targets"][number];

function places(n: number) {
  return `${n} ${n === 1 ? "place" : "places"}`;
}

function areaChoice(
  t: Target,
  occupied: Set<string>,
  count: number,
  currentId?: string,
) {
  const free = t.required_count - t.assigned_count;
  const keeping = currentId === t.id;
  const { remaining, warning } = allocationDemand(t, keeping ? 0 : count);
  const alreadyAssigned = occupied.has(t.id);
  const now =
    free > 0
      ? `${places(free)} left`
      : free < 0
        ? `${-free} over demand`
        : "Full";
  const status = alreadyAssigned
    ? count === 1
      ? "Already assigned"
      : "Already assigned to someone selected"
    : keeping
      ? `Current allocation · ${now} (unchanged)`
      : remaining < 0
        ? `${now} · needs ${places(count)} · over by ${-remaining}`
        : `${now} · ${places(remaining)} left after allocation`;
  const path = allocationAreaPath(t.label);
  const shortName = allocationSubAreaName(t.label, t.sub_area_name);
  return {
    id: t.id,
    ...path,
    shortName,
    shortParent:
      path.path === shortName
        ? ""
        : path.path.endsWith(" / " + shortName)
          ? path.path.slice(0, -(shortName.length + 3))
          : path.parent,
    usable: !alreadyAssigned,
    warning: alreadyAssigned ? null : warning,
    status,
  };
}
type AreaChoice = ReturnType<typeof areaChoice>;
function filterArea(area: AreaChoice, query: string) {
  const path = area.path.toLocaleLowerCase();
  return query
    .toLocaleLowerCase()
    .trim()
    .split(/\s+/)
    .every((word) => path.includes(word));
}

export function PlacementForm({
  host,
  targets,
  count,
  hiddenCount,
  personName,
  headingRef,
  current,
  initialTargetId,
  inline = false,
  initialRole,
  openAreaOnMount = false,
  teamPreview,
  placements,
  pending,
  saveDisabled = false,
  onSave,
  onCancel,
}: {
  host: TourHost;
  targets: Target[];
  count: number;
  hiddenCount?: number;
  personName?: string;
  headingRef?: Ref<HTMLHeadingElement>;
  current?: Placement;
  initialTargetId?: string;
  inline?: boolean;
  initialRole?: TourAllocationRole;
  openAreaOnMount?: boolean;
  teamPreview?: {
    assignments: TourAllocationWorkspace["assignments"];
    candidateById: ReadonlyMap<
      string,
      TourAllocationWorkspace["candidates"][number]
    >;
    pickedSubmissionIds: readonly string[];
  };
  placements: Placement[];
  pending: boolean;
  saveDisabled?: boolean;
  onSave: (
    target: string,
    notes: string,
    role: TourAllocationRole,
  ) => Promise<void>;
  onCancel: () => void;
}) {
  const uid = useId();
  const [{ target: chosenTarget, notes }, update] = useState({
    target: undefined as string | undefined,
    notes: current?.notes ?? "",
  });
  const target = chosenTarget ?? current?.target_id ?? initialTargetId ?? "";
  const [noteOpen, setNoteOpen] = useState(Boolean(notes));
  const [role, setRole] = useState<TourAllocationRole>(
    initialRole ?? current?.role ?? "SEVADAR",
  );
  const [pickerOpen, setPickerOpen] = useState(openAreaOnMount);
  const areaInput = useRef<HTMLInputElement>(null);
  const roleSelect = useRef<HTMLSelectElement>(null);
  const noteInput = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (inline) {
      const control = initialRole && !openAreaOnMount ? roleSelect : areaInput;
      control.current?.focus({ preventScroll: true });
      if (openAreaOnMount) areaInput.current?.select();
    }
  }, [inline, initialRole, openAreaOnMount]);
  const options = useMemo(() => {
    const occupied = new Set(placements.map((p) => p.target_id));
    return targets
      .map((t) => areaChoice(t, occupied, count, current?.target_id))
      .sort(
        (a, b) =>
          Number(b.usable) - Number(a.usable) ||
          Number(!!a.warning) - Number(!!b.warning) ||
          a.name.localeCompare(b.name) ||
          a.path.localeCompare(b.path),
      );
  }, [placements, targets, count, current?.target_id]);
  const selected = options.find((t) => t.id === target) ?? null;
  const canSave =
    !pending && !saveDisabled && !pickerOpen && !!selected?.usable;
  const projection = useMemo(
    () =>
      !current &&
      canSave &&
      teamPreview &&
      count > 0 &&
      teamPreview.pickedSubmissionIds.length === count
        ? computeAreaGenderProjection(
            teamPreview.assignments,
            teamPreview.candidateById,
            target,
            teamPreview.pickedSubmissionIds,
          )
        : null,
    [current, canSave, teamPreview, count, target],
  );

  return (
    <form
      className={inline ? styles.inlinePanel : styles.panel}
      aria-labelledby={uid + "-heading"}
      aria-describedby={hiddenCount !== undefined ? uid + "-scope" : undefined}
      onSubmit={(e) => {
        e.preventDefault();
        if (canSave) void onSave(target, notes, role);
      }}
      onKeyDown={(e) => {
        // Enter in the input browses or picks; only the explicit save action assigns.
        if (
          e.key === "Enter" &&
          e.target instanceof HTMLElement &&
          (e.target.getAttribute("role") === "combobox" ||
            (inline && e.target instanceof HTMLInputElement))
        ) {
          e.preventDefault();
        }
        if (
          e.key === "Escape" &&
          !pickerOpen &&
          !pending &&
          !e.defaultPrevented
        ) {
          e.preventDefault();
          onCancel();
        }
      }}
    >
      <div className={styles.title}>
        <h3
          id={uid + "-heading"}
          tabIndex={-1}
          ref={headingRef}
          className={styles.heading}
        >
          {current
            ? `Edit allocation for ${current.display_name}`
            : personName
              ? `Assign seva to ${personName}`
              : `Assign seva to ${count} selected`}
        </h3>
        {hiddenCount !== undefined && (
          <p className={styles.scope} id={uid + "-scope"}>
            This will assign{" "}
            {count === 1
              ? "the selected person"
              : `all ${count} selected people`}
            . {hiddenCount} outside the current filters.
          </p>
        )}
      </div>
      <div className={styles.picker}>
        <label className={styles.label} htmlFor={uid + "-area"}>
          Seva area
        </label>
        <Combobox.Root<AreaChoice>
          items={options}
          value={selected}
          disabled={pending}
          autoHighlight
          filter={filterArea}
          itemToStringLabel={(area) => (inline ? area.shortName : area.path)}
          itemToStringValue={(area) => area.id}
          isItemEqualToValue={(a, b) => a.id === b.id}
          open={pickerOpen}
          onOpenChange={setPickerOpen}
          onValueChange={(area) => {
            if (!area || area.usable)
              update((previous) => ({ ...previous, target: area?.id ?? "" }));
          }}
        >
          <Combobox.InputGroup className={styles.inputGroup}>
            <Combobox.Input
              ref={areaInput}
              id={uid + "-area"}
              aria-label="Seva area"
              aria-describedby={
                selected && !pickerOpen ? uid + "-capacity" : undefined
              }
              placeholder="Search or choose an area…"
              className={styles.input}
            />
            <Combobox.Trigger
              type="button"
              aria-label="Show seva areas"
              className={styles.trigger}
            >
              <Icon name="chevDown" width={16} height={16} />
            </Combobox.Trigger>
          </Combobox.InputGroup>
          <Combobox.Portal>
            <Combobox.Positioner
              sideOffset={4}
              align="start"
              className={
                inline
                  ? `${styles.positioner} ${styles.inlinePositioner}`
                  : styles.positioner
              }
            >
              <Combobox.Popup className={styles.popup}>
                <Combobox.Empty className={styles.noResults}>
                  No matching areas.
                </Combobox.Empty>
                <Combobox.List className={styles.list} aria-label="Seva areas">
                  {(area: AreaChoice) => (
                    <Combobox.Item
                      key={area.id}
                      value={area}
                      disabled={!area.usable}
                      className={styles.option}
                    >
                      <span className={styles.optionName}>
                        <strong>{inline ? area.shortName : area.name}</strong>
                        {(inline ? area.shortParent : area.parent) && (
                          <small>
                            {inline ? area.shortParent : area.parent}
                          </small>
                        )}
                      </span>
                      <span className={styles.capacity}>{area.status}</span>
                    </Combobox.Item>
                  )}
                </Combobox.List>
              </Combobox.Popup>
            </Combobox.Positioner>
          </Combobox.Portal>
        </Combobox.Root>
        {selected &&
          !pickerOpen &&
          (selected.warning ? (
            <InlineFeedback
              id={uid + "-capacity"}
              variant="warning"
              description={selected.warning}
            />
          ) : (
            <small
              id={uid + "-capacity"}
              role="status"
              className={styles.selectedStatus}
            >
              {selected.status}
            </small>
          ))}
        {projection && (
          <section
            className={styles.projection}
            aria-label="Projected area team"
            aria-live="polite"
          >
            <strong>Area team if saved</strong>
            <span>Now → after allocation</span>
            <dl>
              {(
                [
                  ["Female", "female"],
                  ["Male", "male"],
                  ["Unknown", "unknownGender"],
                ] as const
              ).map(([label, key]) => (
                <div key={key}>
                  <dt>{label}</dt>
                  <dd>
                    {projection.before[key]} → {projection.after[key]}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        )}
        {!options.some((t) => t.usable) && (
          <p className={styles.empty} role="status">
            {count === 1
              ? "No other area has a place available for this person."
              : "No area has available places for everyone selected. Try a smaller selection."}
          </p>
        )}
      </div>
      <div className={styles.role}>
        <label className={styles.label} htmlFor={uid + "-role"}>
          Seva role
        </label>
        <select
          id={uid + "-role"}
          ref={roleSelect}
          value={role}
          disabled={pending}
          onChange={(e) => setRole(e.target.value as TourAllocationRole)}
        >
          {Object.entries(tourRolesForHost(host)).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </div>
      {noteOpen && (
        <label className={styles.note} htmlFor={uid + "-note"}>
          Allocation notes (optional)
          <input
            id={uid + "-note"}
            ref={noteInput}
            value={notes}
            disabled={pending}
            maxLength={500}
            onChange={(e) =>
              update((previous) => ({ ...previous, notes: e.target.value }))
            }
          />
        </label>
      )}
      <div className={styles.actions}>
        {!noteOpen && (
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            disabled={pending}
            onClick={() => {
              setNoteOpen(true);
              requestAnimationFrame(() =>
                noteInput.current?.focus({ preventScroll: inline }),
              );
            }}
          >
            Add note
          </SimsActionButton>
        )}
        <SimsActionButton
          type="button"
          className="btn btn-ghost btn-sm"
          disabled={pending}
          onClick={onCancel}
        >
          Cancel
        </SimsActionButton>
        <SimsActionButton
          type="submit"
          className="btn btn-primary btn-sm"
          disabled={!canSave}
        >
          {pending
            ? "Saving…"
            : selected?.warning
              ? "Assign anyway"
              : current
                ? "Save changes"
                : "Assign seva"}
        </SimsActionButton>
      </div>
    </form>
  );
}
