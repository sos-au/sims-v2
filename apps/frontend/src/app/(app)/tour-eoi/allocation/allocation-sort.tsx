import type { ReactNode } from "react";
import styles from "./resizable-roster-table.module.css";

export type Direction = "asc" | "desc";
export type TableSort<K extends string> = {
  key: K;
  direction: Direction;
} | null;

export function nextSort<K extends string>(
  current: TableSort<K>,
  key: K,
  first: Direction = "asc",
): TableSort<K> {
  if (current?.key !== key) return { key, direction: first };
  if (current.direction !== first) return null;
  return { key, direction: first === "asc" ? "desc" : "asc" };
}

const collator = new Intl.Collator(undefined, {
  sensitivity: "base",
  numeric: true,
});

// Derive each displayed sort value once, keeping missing values last either way.
export function orderRows<T extends { display_name: string }>(
  rows: readonly T[],
  direction: Direction,
  value: (row: T) => string | number | null | undefined,
) {
  const sign = direction === "asc" ? 1 : -1;
  return rows
    .map((row) => ({ row, key: value(row) ?? null }))
    .sort(({ row: a, key: x }, { row: b, key: y }) => {
      if (x === null || y === null) {
        if (x !== y) return x === null ? 1 : -1;
      } else {
        const diff =
          typeof x === "number" && typeof y === "number"
            ? x - y
            : collator.compare(String(x), String(y));
        if (diff) return sign * diff;
      }
      return collator.compare(a.display_name, b.display_name);
    })
    .map(({ row }) => row);
}

export function SortHeader({
  label,
  direction,
  onSort,
  title,
  column,
  children,
  hint,
}: {
  label: string;
  direction?: Direction;
  onSort?: () => void;
  title?: string;
  column?: string;
  children?: ReactNode;
  hint?: string;
}) {
  const order =
    direction === "asc"
      ? "ascending"
      : direction === "desc"
        ? "descending"
        : undefined;
  return (
    <th
      scope="col"
      data-roster-column={column}
      aria-label={column ? label : undefined}
      aria-sort={order}
      title={title}
    >
      {onSort ? (
        <button
          type="button"
          className={styles.sortButton}
          onClick={onSort}
          title={
            order
              ? `Sorted ${hint ?? order}. Click to change.`
              : `Sort by ${label.toLowerCase()}`
          }
        >
          {label}
          <span aria-hidden="true" className={styles.sortIcon}>
            {direction === "asc" ? "▲" : direction === "desc" ? "▼" : "⇅"}
          </span>
        </button>
      ) : (
        label
      )}
      {children}
    </th>
  );
}
