"use client";

import type { RoleCentreRef } from "@/lib/api-types";

interface CentrePickerProps {
  centres: RoleCentreRef[];
  selectedIds: string[];
  onToggle: (centreId: string) => void;
  /** Set only for an assigner who may give all-centres grants. */
  allCentres?: boolean;
  onAllCentresChange?: (value: boolean) => void;
}

const CHECK_ROW = "flex items-center gap-2 text-sm";

export function CentrePicker({
  centres,
  selectedIds,
  onToggle,
  allCentres,
  onAllCentresChange,
}: CentrePickerProps) {
  const showAllBox = onAllCentresChange !== undefined;
  const listLocked = showAllBox && allCentres === true;
  const noneTicked = !listLocked && selectedIds.length === 0;
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-medium">Centres</legend>
      {showAllBox && (
        <label className={CHECK_ROW}>
          <input
            type="checkbox"
            checked={allCentres === true}
            onChange={(event) => onAllCentresChange(event.target.checked)}
          />
          All centres, including centres added later
        </label>
      )}
      <div className="grid max-h-48 gap-2 overflow-y-auto rounded-lg border border-border px-3 py-2 sm:grid-cols-2">
        {centres.map((centre) => (
          <label
            key={centre.id}
            className={`${CHECK_ROW} ${listLocked ? "text-muted-foreground" : ""}`}
          >
            <input
              type="checkbox"
              checked={listLocked || selectedIds.includes(centre.id)}
              disabled={listLocked}
              onChange={() => onToggle(centre.id)}
            />
            {centre.name}
          </label>
        ))}
      </div>
      {noneTicked && (
        <p className="text-xs text-destructive" role="alert">
          Tick at least one centre.
        </p>
      )}
    </fieldset>
  );
}
