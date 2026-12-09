import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import { useEffect, useRef, useState } from "react";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import { normalizeApiError } from "@/lib/api-error";
import { feedback } from "@/lib/feedback";
import type { TourAllocationRole, TourHost } from "@/lib/tour-allocation";
import type { AllocationChange } from "@/lib/tour-allocation-api";
import { PlacementForm } from "./placement-form";

type Placement = TourAllocationWorkspace["assignments"][number];

export function SavedAllocationEditor({
  host,
  baseline,
  latest,
  data,
  pending,
  inline = false,
  initialRole,
  openAreaOnMount,
  update,
  close,
  reload,
}: {
  host: TourHost;
  baseline: Placement;
  latest: Placement;
  data: TourAllocationWorkspace;
  pending: boolean;
  inline?: boolean;
  initialRole?: TourAllocationRole;
  openAreaOnMount?: boolean;
  update: (
    change: Extract<AllocationChange, { action: "update" }>,
  ) => Promise<unknown>;
  close: () => void;
  reload: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const mounted = useRef(false);
  const [error, setError] = useState("");
  useEffect(() => {
    mounted.current = true;
    if (!inline) heading.current?.focus();
    return () => {
      mounted.current = false;
    };
  }, [inline]);
  const conflicted = !!error && latest.version !== baseline.version;
  return (
    <>
      {error && (
        <div role="alert">
          {conflicted ? (
            <>
              The saved allocation has changed. Review the latest version before
              saving again.{" "}
              <SimsActionButton
                type="button"
                className="btn btn-outline btn-sm"
                onClick={reload}
              >
                Discard my edits and load latest
              </SimsActionButton>
            </>
          ) : (
            error
          )}
        </div>
      )}
      <PlacementForm
        host={host}
        current={baseline}
        inline={inline}
        initialRole={initialRole}
        openAreaOnMount={openAreaOnMount}
        headingRef={heading}
        count={1}
        targets={data.targets}
        pending={pending}
        saveDisabled={conflicted || !latest.eligible}
        placements={data.assignments.filter(
          (a) =>
            (a.submission_id === baseline.submission_id ||
              (!!baseline.sevadar_id &&
                a.sevadar_id === baseline.sevadar_id)) &&
            a.id !== baseline.id,
        )}
        onSave={async (target_id, notes, role) => {
          if (conflicted) return;
          setError("");
          try {
            // Submit the revision the planner opened, never a newer one from a refetch.
            await update({
              action: "update",
              id: baseline.id,
              body: { target_id, notes, role, version: baseline.version },
            });
            const area =
              data.targets.find((t) => t.id === target_id)?.label ??
              "seva area";
            feedback.success(`${baseline.display_name} assigned to ${area}`);
            if (mounted.current) close();
          } catch (err) {
            if (!mounted.current) return;
            const message = normalizeApiError(err, {
              title: "Allocation not saved",
              description: "Review the current places and try saving again.",
            });
            setError(`${message.title}. ${message.description}`);
          }
        }}
        onCancel={close}
      />
    </>
  );
}
