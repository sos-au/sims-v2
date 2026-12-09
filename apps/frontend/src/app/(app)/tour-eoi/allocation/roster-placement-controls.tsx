import { Icon } from "@/components/icon";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import {
  tourRoleLabel,
  tourRolesForHost,
  type TourAllocationRole,
  type TourHost,
} from "@/lib/tour-allocation";
import { allocationSubAreaName } from "./area-path";
import styles from "./workspace.module.css";

type Placement = TourAllocationWorkspace["assignments"][number];
export type RowTrigger = HTMLButtonElement | HTMLSelectElement;

/** Keep these controls mounted while the anchored editor is open. */
export function RosterPlacementControls({
  host,
  name,
  placements,
  disabled,
  removalPending,
  onOpen,
  onRemove,
  activePlacementId,
}: {
  host: TourHost;
  name: string;
  placements: Placement[];
  disabled: boolean;
  removalPending: boolean;
  onOpen: (
    trigger: RowTrigger,
    placement?: Placement,
    role?: TourAllocationRole,
  ) => void;
  onRemove?: (placement: Placement) => void;
  activePlacementId?: string;
}) {
  const roles = tourRolesForHost(host);
  return (
    <div className={styles.inlinePlacements}>
      {placements.map((a) => (
        <div
          key={a.id}
          role="group"
          aria-label={`Saved allocation: ${a.target_label}`}
          data-placement-controls
          className={styles.savedPlacement}
        >
          <div className={styles.placementValues}>
            <strong title={a.target_label}>
              {allocationSubAreaName(a.target_label, a.sub_area_name)}
            </strong>
            <span>{tourRoleLabel(host, a.role)}</span>
          </div>
          <div className={styles.inlineChoices}>
            <button
              type="button"
              data-row-area
              aria-haspopup="dialog"
              aria-expanded={activePlacementId === a.id}
              className={styles.assignButton}
              aria-label={`Edit ${a.target_label} for ${name}`}
              disabled={disabled || !a.eligible}
              onClick={(e) => onOpen(e.currentTarget, a)}
            >
              Edit
            </button>
            {onRemove && (
              <button
                type="button"
                className={styles.removePlacement}
                aria-label={`Remove ${a.target_label} from ${name}`}
                aria-haspopup="dialog"
                disabled={removalPending}
                onClick={() => onRemove(a)}
              >
                Remove
              </button>
            )}
          </div>
        </div>
      ))}
      <div data-placement-controls>
        <div className={styles.inlineChoices}>
          <button
            type="button"
            data-row-area
            aria-haspopup="dialog"
            aria-expanded={activePlacementId === "new"}
            className={
              placements.length ? styles.addAnother : styles.assignButton
            }
            aria-label={`Assign seva to ${name}`}
            disabled={disabled}
            onClick={(e) => onOpen(e.currentTarget)}
          >
            {placements.length ? "+ Add another area" : "Choose area…"}
            {!placements.length && (
              <Icon name="chevDown" width={14} height={14} />
            )}
          </button>
          {!placements.length && (
            <select
              data-row-role
              className={styles.inlineRole}
              aria-label={`Role for new allocation for ${name}`}
              value="SEVADAR"
              disabled={disabled}
              onChange={(e) =>
                onOpen(
                  e.currentTarget,
                  undefined,
                  e.target.value as TourAllocationRole,
                )
              }
            >
              {Object.entries(roles).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          )}
        </div>
      </div>
    </div>
  );
}
