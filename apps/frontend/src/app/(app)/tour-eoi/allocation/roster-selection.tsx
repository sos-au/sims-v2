import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import styles from "./roster-selection.module.css";

export const SELECTION_LIMIT = 100;

type SelectionControls = {
  selected: ReadonlySet<string>;
  disabled: boolean;
  onSelect: (ids: string[], checked: boolean) => void;
};

/** Select/deselect exactly this page, never silently truncate a page to the limit. */
export function RosterPageCheckbox({
  pageIds,
  selected,
  disabled,
  onSelect,
}: SelectionControls & { pageIds: string[] }) {
  if (!pageIds.length) return null;
  const picked = pageIds.filter((id) => selected.has(id)).length;
  const full = picked === pageIds.length;
  const fits = pageIds.length - picked <= SELECTION_LIMIT - selected.size;
  return (
    <label
      className={styles.pageToggle}
      title={
        fits
          ? "Select this page"
          : "Selecting this page would exceed the 100-person limit"
      }
    >
      <input
        type="checkbox"
        data-roster-page-select=""
        aria-label="Select this page"
        checked={full}
        ref={(box) => {
          if (box) box.indeterminate = picked > 0 && !full;
        }}
        disabled={disabled || (!full && !fits)}
        onChange={(event) => onSelect(pageIds, event.currentTarget.checked)}
      />
    </label>
  );
}

/** Select all matching results, or just the next batch that fits in the selection. */
export function RosterSelectMatching({
  matchingIds,
  selected,
  disabled,
  onSelect,
}: SelectionControls & { matchingIds: string[] }) {
  const remaining = SELECTION_LIMIT - selected.size;
  if (remaining <= 0 || !matchingIds.length) return null;
  const unpicked = matchingIds.filter((id) => !selected.has(id));
  if (!unpicked.length) return null;
  const batch = unpicked.slice(0, remaining);
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      data-roster-select-matching=""
      disabled={disabled}
      onClick={(event) => {
        const trigger = event.currentTarget;
        const roster = trigger.closest("section");
        const restore = trigger === document.activeElement;
        onSelect(batch, true);
        if (restore && roster)
          requestAnimationFrame(() => {
            if (!trigger.isConnected) {
              roster
                .querySelector<HTMLElement>(
                  "[data-roster-bulk-assign]:not(:disabled)",
                )
                ?.focus({ preventScroll: true });
            }
          });
      }}
    >
      {unpicked.length <= remaining
        ? `Select all ${matchingIds.length} matching`
        : `Add next ${batch.length} matching`}
    </Button>
  );
}

export function RosterSelection({
  selected,
  hiddenCount,
  disabled,
  pending,
  open,
  onClear,
  onAssign,
  deallocate,
}: {
  selected: ReadonlySet<string>;
  hiddenCount: number;
  disabled: boolean;
  pending: boolean;
  open: boolean;
  onClear: () => void;
  onAssign: (button: HTMLButtonElement) => void;
  deallocate?: ReactNode;
}) {
  if (!selected.size) return null;
  return (
    <div className={styles.toolbar} role="group" aria-label="Roster selection">
      <span className={styles.status} role="status" aria-atomic="true">
        {selected.size} selected
        {hiddenCount > 0 && ` · ${hiddenCount} hidden by current filters`}
        {selected.size >= SELECTION_LIMIT && " · 100-person limit reached"}
      </span>
      <div className={styles.actions}>
        <Button
          type="button"
          size="sm"
          disabled={disabled}
          data-roster-bulk-assign=""
          aria-expanded={open}
          aria-haspopup="dialog"
          onClick={(event) => onAssign(event.currentTarget)}
        >
          Assign selected
        </Button>
        {deallocate}
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={pending}
          onClick={(event) => {
            // Clear unmounts this toolbar. Keep keyboard focus in the roster,
            // without scrolling away from a person further down the page.
            const roster = event.currentTarget.closest("section");
            const restore = event.currentTarget === document.activeElement;
            onClear();
            if (restore && roster)
              requestAnimationFrame(() => {
                const next =
                  roster.querySelector<HTMLElement>(
                    "[data-roster-select-matching]:not(:disabled)",
                  ) ??
                  roster.querySelector<HTMLElement>(
                    "[data-roster-page-select]:not(:disabled)",
                  ) ??
                  roster.querySelector<HTMLElement>("h2[tabindex]");
                next?.focus({ preventScroll: true });
              });
          }}
        >
          Clear selection
        </Button>
      </div>
    </div>
  );
}
