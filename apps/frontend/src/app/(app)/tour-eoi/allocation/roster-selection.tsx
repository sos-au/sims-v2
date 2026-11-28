import type { ReactNode } from "react";
import styles from "./workspace.module.css";

export const SELECTION_LIMIT = 100;

export function RosterSelection({
  matchingIds,
  pageIds,
  selected,
  hiddenCount,
  disabled,
  pending,
  open,
  onSelect,
  onClear,
  onAssign,
  deallocate,
}: {
  matchingIds: string[];
  pageIds: string[];
  selected: Set<string>;
  hiddenCount: number;
  disabled: boolean;
  pending: boolean;
  open: boolean;
  onSelect: (ids: string[], checked: boolean) => void;
  onClear: () => void;
  onAssign: (button: HTMLButtonElement) => void;
  deallocate?: ReactNode;
}) {
  if (!matchingIds.length && !selected.size) return null;
  const remaining = SELECTION_LIMIT - selected.size;
  const pagePicked = pageIds.filter((id) => selected.has(id)).length;
  const pageFull = !!pageIds.length && pagePicked === pageIds.length;
  const fitsPage = pageIds.length - pagePicked <= remaining;
  const unpicked = matchingIds.filter((id) => !selected.has(id));
  const batchSize = Math.min(remaining, unpicked.length);

  return (
    <div
      className={styles.selectBand}
      role="group"
      aria-label="Roster selection"
    >
      {!!pageIds.length && (
        <label className={styles.actions}>
          <input
            type="checkbox"
            checked={pageFull}
            ref={(box) => {
              if (box) box.indeterminate = !pageFull && pagePicked > 0;
            }}
            disabled={disabled || !fitsPage}
            onChange={(e) => onSelect(pageIds, e.target.checked)}
          />
          Select this page
        </label>
      )}
      {batchSize > 0 && (
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          disabled={disabled}
          onClick={() => onSelect(unpicked.slice(0, batchSize), true)}
        >
          {unpicked.length <= remaining
            ? `Select all ${matchingIds.length} matching`
            : `Add next ${batchSize} matching`}
        </button>
      )}
      <span className={styles.subtle} role="status">
        {selected.size} selected
        {hiddenCount > 0 && ` · ${hiddenCount} hidden by current filters`}
        {remaining === 0 && " · 100-person limit reached"}
      </span>
      {selected.size > 0 && (
        <div className={styles.actions}>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={disabled}
            aria-expanded={open}
            onClick={(e) => onAssign(e.currentTarget)}
          >
            Assign selected
          </button>
          {deallocate}
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            disabled={pending}
            onClick={onClear}
          >
            Clear selection
          </button>
        </div>
      )}
    </div>
  );
}
