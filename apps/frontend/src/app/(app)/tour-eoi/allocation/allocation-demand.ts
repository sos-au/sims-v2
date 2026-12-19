import type { TourAllocationWorkspace } from "@/lib/api-types";

/** Only new placements increase the headcount. Editing in place adds none. */
export function allocationDemand(
  target: TourAllocationWorkspace["targets"][number],
  additions: number,
) {
  const projected = target.assigned_count + additions;
  const remaining = target.required_count - projected;
  return {
    remaining,
    warning:
      additions > 0 && remaining < 0
        ? `Over demand by ${-remaining}: ${projected} allocated after saving, ${target.required_count} requested.`
        : null,
  };
}
