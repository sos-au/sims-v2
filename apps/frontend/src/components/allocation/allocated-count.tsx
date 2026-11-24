import type { AllocationReportRow } from "@/lib/api-types";

/** Use the report's basis, not an event name or the viewer's nominal role. */
export function AllocatedCount({ row }: { row: AllocationReportRow }) {
  return (
    <>
      {row.allocated}
      <small className="muted" style={{ display: "block" }}>
        {row.allocation_source === "tour_planner"
          ? "Planned placements"
          : "Live seva"}
      </small>
    </>
  );
}
