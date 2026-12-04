"use client";

import { Badge } from "@/components/ui/badge";
import type { RoleCentreRef } from "@/lib/api-types";
import { MARK_TEXT, type CentreMark } from "./role-centres";

interface CentrePickerProps {
  centres: RoleCentreRef[];
  selectedIds: string[];
  onToggle: (centreId: string) => void;
  /** Set only for an assigner who may give all-centres grants. */
  allCentres?: boolean;
  onAllCentresChange?: (value: boolean) => void;
  /** Present when the user already holds the role, so each centre shows its state. */
  markFor?: (centreId: string) => CentreMark | undefined;
}

const CHECK_ROW = "flex min-h-8 items-center gap-2 text-sm";
const CHECKBOX = "size-4 shrink-0 accent-primary";

function MarkBadge({ mark, id }: { mark: CentreMark | undefined; id: string }) {
  if (!mark) return null;
  return (
    <Badge
      id={id}
      variant={mark === "remove" ? "destructive" : "outline"}
      className="shrink-0"
    >
      {MARK_TEXT[mark]}
    </Badge>
  );
}

export function CentrePicker({
  centres,
  selectedIds,
  onToggle,
  allCentres,
  onAllCentresChange,
  markFor,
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
            className={CHECKBOX}
            checked={allCentres === true}
            onChange={(event) => onAllCentresChange(event.target.checked)}
          />
          All centres, including centres added later
        </label>
      )}
      <div className="grid max-h-48 gap-x-4 gap-y-1 overflow-y-auto rounded-lg border border-border px-3 py-2 sm:grid-cols-2">
        {centres.map((centre) => {
          const mark = markFor?.(centre.id);
          const markId = `centre-mark-${centre.id}`;
          return (
            <div key={centre.id} className="flex items-center gap-2">
              <label
                className={`${CHECK_ROW} min-w-0 flex-1 ${listLocked ? "text-muted-foreground" : ""}`}
              >
                <input
                  type="checkbox"
                  className={CHECKBOX}
                  checked={listLocked || selectedIds.includes(centre.id)}
                  disabled={listLocked}
                  aria-describedby={mark ? markId : undefined}
                  onChange={() => onToggle(centre.id)}
                />
                <span className="min-w-0 break-words">{centre.name}</span>
              </label>
              <MarkBadge mark={mark} id={markId} />
            </div>
          );
        })}
      </div>
      {noneTicked && (
        <p className="text-xs text-destructive" role="alert">
          Tick at least one centre.
        </p>
      )}
    </fieldset>
  );
}
