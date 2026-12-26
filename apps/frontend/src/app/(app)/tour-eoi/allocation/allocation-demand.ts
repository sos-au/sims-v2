import type { TourAllocationWorkspace } from "@/lib/api-types";

const places = (count: number) =>
  `${count} ${count === 1 ? "place" : "places"}`;
const people = (count: number) =>
  `${count} ${count === 1 ? "person" : "people"}`;

/** Places left before saving: positive below demand, negative above it. */
export function demandStatus(remaining: number) {
  if (remaining > 0) return `${places(remaining)} left`;
  return remaining < 0 ? `${-remaining} over demand` : "Demand met";
}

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
        ? `Over demand by ${-remaining}: ${projected} allocated after saving, ${target.required_count} requested. To stay within demand, remove ${people(-remaining)}.`
        : null,
  };
}
