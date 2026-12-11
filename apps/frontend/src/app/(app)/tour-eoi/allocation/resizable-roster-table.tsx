"use client";

import { RecordsTable as SimsRecordsTable } from "@/components/ui/material-controls";
import {
  useId,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type CSSProperties,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import {
  lastTourSevaLabel,
  type RosterSort,
  type RosterSortKey,
} from "./roster-review";
import { RosterColumns } from "./roster-columns";
import workspace from "./workspace.module.css";
import styles from "./resizable-roster-table.module.css";

// Keep the indexes stable for previously saved widths, even when a column is hidden.
// Widths saved before the Age column existed are upgraded in readWidths.
const columns = [
  {
    id: "applicant",
    label: "Applicant",
    min: 168,
    weight: 20,
    optional: false,
  },
  {
    id: "attendance",
    label: "Attendance",
    min: 112,
    weight: 10,
    optional: true,
  },
  {
    id: "age",
    label: "Age",
    min: 80,
    weight: 6,
    optional: true,
  },
  {
    id: "availability",
    label: "Availability",
    min: 112,
    weight: 17,
    optional: true,
  },
  {
    id: "current",
    label: "Current seva",
    min: 104,
    weight: 14,
    optional: true,
  },
  {
    id: "last",
    label: lastTourSevaLabel,
    min: 104,
    weight: 13,
    optional: true,
  },
  {
    id: "allocation",
    label: "Tour allocation",
    min: 168,
    weight: 26,
    optional: false,
  },
];
const optionalColumns = columns.filter(({ optional }) => optional);
const sortKeys: Record<string, RosterSortKey | undefined> = {
  applicant: "name",
  attendance: "attendance",
  age: "age",
};
const directionWords = {
  name: { asc: "A to Z", desc: "Z to A" },
  attendance: { asc: "least first", desc: "most first" },
  age: { asc: "youngest first", desc: "oldest first" },
} as const;
const headerTitles: Record<string, string> = {
  [lastTourSevaLabel]:
    "Areas served in the two calendar years before this event",
  Age: "Approximate: the age reached this calendar year",
};
const AGE_INDEX = columns.findIndex(({ id }) => id === "age");
const MAX = 800;
const KEY = "sims.eoi.roster-column-widths.v1";
const HIDDEN_KEY = "sims.eoi.roster-hidden-columns.v1";
const clamp = (n: number, min: number) =>
  Math.min(MAX, Math.max(min, Math.round(n)));
const serverSnapshot = () => null;
const subscribe = (fn: () => void) => {
  window.addEventListener("storage", fn);
  return () => window.removeEventListener("storage", fn);
};
function storedItem(key: string) {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}
const storedSnapshot = () => storedItem(KEY);
const hiddenSnapshot = () => storedItem(HIDDEN_KEY);
function readHidden(raw: string | null): string[] {
  try {
    const ids: unknown = raw ? JSON.parse(raw) : null;
    return Array.isArray(ids)
      ? optionalColumns.filter(({ id }) => ids.includes(id)).map(({ id }) => id)
      : [];
  } catch {
    return [];
  }
}
function readWidths(raw: string | null): number[] | null {
  if (!raw) return null;
  try {
    let input: unknown = JSON.parse(raw);
    // Saved before the Age column: keep those widths, add Age at its minimum.
    if (Array.isArray(input) && input.length === columns.length - 1) {
      input = [
        ...input.slice(0, AGE_INDEX),
        columns[AGE_INDEX].min,
        ...input.slice(AGE_INDEX),
      ];
    }
    if (
      Array.isArray(input) &&
      input.length === columns.length &&
      input.every((n) => typeof n === "number" && Number.isFinite(n))
    ) {
      return input.map((n, i) => clamp(n, columns[i].min));
    }
  } catch {
    // Invalid or unavailable browser storage must not block the roster.
  }
  return null;
}

export function ResizableRosterTable({
  attendanceLabel,
  children,
  toolsContainer,
  selectionControl,
  sort = null,
  onSort,
  sortControl,
}: {
  attendanceLabel: string;
  children: ReactNode;
  toolsContainer?: HTMLElement | null;
  selectionControl?: ReactNode;
  sort?: RosterSort;
  onSort?: (key: RosterSortKey) => void;
  /** Shown instead of the sortable headers once the roster becomes cards. */
  sortControl?: ReactNode;
}) {
  const tableId = useId();
  const table = useRef<HTMLTableElement>(null);
  const stored = useSyncExternalStore(
    subscribe,
    storedSnapshot,
    serverSnapshot,
  );
  const initial = useMemo(() => readWidths(stored), [stored]);
  const [local, setLocal] = useState<number[] | null | undefined>(undefined);
  const widths = local === undefined ? initial : local;
  const hiddenStored = useSyncExternalStore(
    subscribe,
    hiddenSnapshot,
    serverSnapshot,
  );
  const initialHidden = useMemo(() => readHidden(hiddenStored), [hiddenStored]);
  const [localHidden, setLocalHidden] = useState<string[] | undefined>(
    undefined,
  );
  const hidden = localHidden ?? initialHidden;
  const visible = columns
    .map((column, i) => ({ ...column, i }))
    .filter(({ id }) => !hidden.includes(id));
  const totalWeight = visible.reduce((sum, { weight }) => sum + weight, 0);
  const drag = useRef<{
    id: number;
    column: number;
    x: number;
    start: number[];
    previous: typeof local;
  } | null>(null);
  const [naturalWidths, setNaturalWidths] = useState<number[] | null>(null);
  function measure() {
    const head = table.current?.tHead;
    return columns.map(({ id, min }, i) =>
      clamp(
        head
          ?.querySelector(`th[data-roster-column="${id}"]`)
          ?.getBoundingClientRect().width ||
          widths?.[i] ||
          min,
        min,
      ),
    );
  }
  function resized(start: number[], index: number, width: number) {
    const next = [...start];
    next[index] = clamp(width, columns[index].min);
    // Borrow from the next column first. Once it is at its minimum the table
    // grows inside its scrollport instead of crushing the rest of the roster.
    const neighbor = visible.find(({ i }) => i > index)?.i;
    if (neighbor !== undefined) {
      next[neighbor] = clamp(
        start[neighbor] - (next[index] - start[index]),
        columns[neighbor].min,
      );
    }
    return next;
  }
  function commit(next: number[] | null) {
    setLocal(next);
    try {
      if (next) window.localStorage.setItem(KEY, JSON.stringify(next));
      else window.localStorage.removeItem(KEY);
    } catch {
      // The in-memory layout still works when storage is blocked.
    }
  }
  function setHidden(next: string[]) {
    setLocalHidden(next);
    try {
      if (next.length)
        window.localStorage.setItem(HIDDEN_KEY, JSON.stringify(next));
      else window.localStorage.removeItem(HIDDEN_KEY);
    } catch {
      // Only this browser's display preference is stored, never applicant data.
    }
  }
  const tools = (
    <RosterColumns
      options={optionalColumns}
      hidden={hidden}
      resized={Boolean(widths)}
      onToggle={(id) =>
        setHidden(
          hidden.includes(id)
            ? hidden.filter((item) => item !== id)
            : [...hidden, id],
        )
      }
      onResetWidths={() => commit(null)}
      onResetAll={() => {
        setHidden([]);
        commit(null);
      }}
    />
  );
  return (
    <div className={workspace.reviewContainer}>
      {toolsContainer === undefined
        ? tools
        : toolsContainer
          ? createPortal(tools, toolsContainer)
          : null}
      {sortControl && <div className={styles.sortControl}>{sortControl}</div>}
      <div className={styles.scroll}>
        <SimsRecordsTable
          ref={table}
          id={tableId}
          aria-label="Eligible EOI roster"
          className={`${workspace.reviewTable} ${styles.table}`}
          data-hidden-columns={hidden.length ? hidden.join(" ") : undefined}
          data-select-page={selectionControl ? "true" : undefined}
          data-sized={widths ? "true" : undefined}
          style={
            widths
              ? ({
                  "--roster-width": `calc(2.5rem + ${visible.reduce((sum, { i }) => sum + widths[i], 0)}px)`,
                } as CSSProperties)
              : undefined
          }
        >
          <colgroup className={styles.columns}>
            <col data-roster-column="selection" style={{ width: "2.5rem" }} />
            {visible.map(({ id, weight, i }) => (
              <col
                key={id}
                data-roster-column={id}
                style={{
                  width:
                    widths?.[i] ??
                    (id === "allocation"
                      ? undefined
                      : `${(weight / totalWeight) * 100}%`),
                }}
              />
            ))}
          </colgroup>
          <thead>
            <tr>
              <th scope="col" data-roster-column="selection">
                {selectionControl ?? <span className="sr-only">Selection</span>}
              </th>
              {visible.map(({ id, label, min, i }) => {
                const text = label === "Attendance" ? attendanceLabel : label;
                const sortKey = onSort ? sortKeys[id] : undefined;
                const sorted = sortKey && sort?.key === sortKey ? sort : null;
                return (
                  <th
                    key={id}
                    data-roster-column={id}
                    scope="col"
                    aria-label={text}
                    aria-sort={
                      sorted
                        ? sorted.direction === "asc"
                          ? "ascending"
                          : "descending"
                        : undefined
                    }
                    title={headerTitles[label]}
                  >
                    {sortKey ? (
                      <button
                        type="button"
                        className={styles.sortButton}
                        onClick={() => onSort?.(sortKey)}
                        title={
                          sorted
                            ? `Sorted ${directionWords[sortKey][sorted.direction]}. Click to change.`
                            : `Sort by ${label.toLowerCase()}`
                        }
                      >
                        {text}
                        <span aria-hidden="true" className={styles.sortIcon}>
                          {sorted
                            ? sorted.direction === "asc"
                              ? "\u25B2"
                              : "\u25BC"
                            : "\u21C5"}
                        </span>
                      </button>
                    ) : (
                      text
                    )}
                    <span
                      role="separator"
                      tabIndex={0}
                      className={styles.handle}
                      aria-orientation="vertical"
                      aria-label={`Resize ${label} column`}
                      aria-controls={tableId}
                      aria-valuemin={min}
                      aria-valuemax={MAX}
                      aria-valuenow={widths?.[i] ?? naturalWidths?.[i] ?? min}
                      aria-valuetext={
                        widths ? `${widths[i]} pixels` : "Automatic width"
                      }
                      title={`Resize ${label}: drag or use the Left and Right arrow keys`}
                      onFocus={() => setNaturalWidths(measure())}
                      onPointerDown={(e) => {
                        if (e.button !== 0 || drag.current) return;
                        drag.current = {
                          id: e.pointerId,
                          column: i,
                          x: e.clientX,
                          start: measure(),
                          previous: local,
                        };
                        e.currentTarget.setPointerCapture(e.pointerId);
                        e.currentTarget.focus({ preventScroll: true });
                      }}
                      onPointerMove={(e) => {
                        const d = drag.current;
                        if (d?.id === e.pointerId && d.column === i)
                          setLocal(
                            e.clientX === d.x
                              ? d.previous
                              : resized(
                                  d.start,
                                  i,
                                  d.start[i] + e.clientX - d.x,
                                ),
                          );
                      }}
                      onPointerUp={(e) => {
                        const d = drag.current;
                        if (!d || d.id !== e.pointerId || d.column !== i)
                          return;
                        drag.current = null;
                        if (e.clientX !== d.x)
                          commit(
                            resized(d.start, i, d.start[i] + e.clientX - d.x),
                          );
                        else setLocal(d.previous);
                      }}
                      onLostPointerCapture={(e) => {
                        if (drag.current?.id === e.pointerId) {
                          setLocal(drag.current.previous);
                          drag.current = null;
                        }
                      }}
                      onKeyDown={(e) => {
                        if (
                          e.key !== "ArrowLeft" &&
                          e.key !== "ArrowRight" &&
                          e.key !== "Home" &&
                          e.key !== "End"
                        )
                          return;
                        e.preventDefault();
                        const start = measure();
                        const step = e.shiftKey ? 40 : 8;
                        const width =
                          e.key === "Home"
                            ? min
                            : e.key === "End"
                              ? MAX
                              : start[i] +
                                (e.key === "ArrowLeft" ? -step : step);
                        commit(resized(start, i, width));
                      }}
                    />
                  </th>
                );
              })}
            </tr>
          </thead>
          {children}
        </SimsRecordsTable>
      </div>
    </div>
  );
}
