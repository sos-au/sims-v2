"use client";

import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import * as React from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { getApiErrorDetail } from "@/lib/api-error";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import {
  PERSON_DELETION_REASONS,
  useDeletePerson,
  usePersonDeletionPreflight,
  useResolveDeletionReview,
  useRetryPersonDeletion,
  type PersonDeletionRequest,
} from "@/lib/person-deletion-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

type Props = {
  open: boolean;
  type: "SANGAT" | "SEVADAR";
  personId: string;
  onOpenChange: (open: boolean) => void;
  onComplete?: () => void;
};

function humanise(code: string) {
  const words = code.toLowerCase().replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

// Record IDs are UUIDs that mean nothing to an operator, so they are left out;
// the backend already swaps foreign keys for names.
function describeDetail(detail: Record<string, unknown>) {
  return Object.entries(detail)
    .filter(
      ([key, value]) => key !== "id" && !key.endsWith("_id") && value != null,
    )
    .map(([key, value]) => `${humanise(key)}: ${String(value)}`)
    .join(" — ");
}

export function PersonDeleteDialog(props: Props) {
  const resetKey = `${props.open ? "open" : "closed"}:${props.type}:${props.personId}`;
  return <PersonDeleteDialogContent key={resetKey} {...props} />;
}

function PersonDeleteDialogContent({
  open,
  type,
  personId,
  onOpenChange,
  onComplete,
}: Props) {
  const [confirmed, setConfirmed] = React.useState(false);
  const [returned, setReturned] = React.useState<boolean | null>(null);
  const [selected, setSelected] = React.useState<string[]>([]);
  const [reason, setReason] = React.useState("");
  const preflight = usePersonDeletionPreflight(type, personId, open, returned);
  const deletion = useDeletePerson();
  const retry = useRetryPersonDeletion();
  const resolveReview = useResolveDeletionReview();
  const { isNational } = useCurrentUser();
  const data = preflight.data;
  // Only a national administrator can clear a cross-centre duplicate handoff,
  // and the backend records who did it, so offering the control to anyone else
  // would produce a refusal rather than a review.
  // getApiErrorDetail is deliberately `unknown`; only a plain string is worth
  // showing an operator.
  const resolveReviewDetail = getApiErrorDetail(resolveReview.error);
  const resolveReviewError =
    typeof resolveReviewDetail === "string" && resolveReviewDetail.trim()
      ? resolveReviewDetail
      : "The review could not be cleared.";
  const pendingReviewId =
    data?.review_request_id && data.review_request_status !== "RESOLVED"
      ? data.review_request_id
      : null;
  const requiresCardReturn = Boolean(
    data?.required_confirmations.includes("ID_CARDS") ||
    data?.blockers.some((item) => item.code === "RECENT_CARD_ATTENDANCE"),
  );
  const confirmationsComplete = Boolean(
    data &&
    data.required_confirmations.every((item) => selected.includes(item)),
  );
  const canSubmit = Boolean(
    data &&
    data.blockers.length === 0 &&
    confirmationsComplete &&
    confirmed &&
    (!requiresCardReturn || returned === true) &&
    !deletion.isPending,
  );

  const submit = () => {
    if (!data || !canSubmit) return;
    const request: PersonDeletionRequest = {
      confirmed,
      confirmations: selected,
      physical_card_returned: requiresCardReturn ? returned : null,
      reason_code: reason
        ? (reason as PersonDeletionRequest["reason_code"])
        : null,
    };
    deletion.mutate({ type, id: personId, request }, { onSuccess: onComplete });
  };

  const deletionDetail = getApiErrorDetail(deletion.error);
  const operationId =
    deletion.data?.operation_id ||
    (typeof deletionDetail === "object" &&
    deletionDetail !== null &&
    "operation_id" in deletionDetail &&
    typeof deletionDetail.operation_id === "string"
      ? deletionDetail.operation_id
      : undefined);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="task8-dialog task8-delete-dialog">
        <DialogHeader>
          <DialogTitle>
            Delete {type === "SANGAT" ? "Sangat person" : "Sevadar"} permanently
          </DialogTitle>
          <DialogDescription>
            This removes the listed profile data. The action cannot be undone.
          </DialogDescription>
        </DialogHeader>
        <div className="task8-dialog-body">
          {preflight.isPending && (
            <p className="task8-dialog-status">Loading deletion preflight…</p>
          )}
          {preflight.isError && (
            <InlineFeedback
              variant="error"
              title="Could not load deletion preflight"
              description="The deletion preflight could not be loaded."
              action={{
                label: "Retry preflight",
                onClick: () => void preflight.refetch(),
              }}
            />
          )}
          {data && (
            <>
              <div className="task8-delete-groups" aria-label="Deletion counts">
                {data.groups.map((group) => (
                  <details key={group.key}>
                    <summary>
                      {humanise(group.key)}: {group.count}
                    </summary>
                    {group.details.length > 0 && (
                      <ul>
                        {group.details.map((detail, index) => (
                          <li key={index}>{describeDetail(detail)}</li>
                        ))}
                      </ul>
                    )}
                  </details>
                ))}
              </div>
              {data.blockers.map((blocker) => (
                <InlineFeedback
                  key={blocker.code}
                  variant="warning"
                  title="Deletion blocked"
                  description={blocker.message}
                />
              ))}
              {data.review_request_id && (
                <p className="task8-dialog-status" role="status">
                  Duplicate review:{" "}
                  {humanise(data.review_request_status || "pending")}
                  {data.review_request_action
                    ? ` (${humanise(data.review_request_action)})`
                    : ""}
                </p>
              )}
              {pendingReviewId && isNational && (
                <InlineFeedback
                  variant="warning"
                  title="Cross-centre duplicate review"
                  description="This person closely matches a record at another centre. Check that record before clearing the review: deleting the wrong side loses the history that other centre relies on."
                  action={{
                    label: resolveReview.isPending
                      ? "Clearing review…"
                      : "Mark review resolved",
                    onClick: () => {
                      if (resolveReview.isPending) return;
                      resolveReview.mutate(
                        {
                          reviewId: pendingReviewId,
                          action: "PERSON_DELETE_REVIEW_RESOLVED",
                        },
                        { onSuccess: () => void preflight.refetch() },
                      );
                    },
                  }}
                />
              )}
              {pendingReviewId && !isNational && (
                <p className="task8-dialog-status" role="status">
                  A national administrator has to clear this review before the
                  deletion can go ahead.
                </p>
              )}
              {resolveReview.isError && (
                <InlineFeedback
                  variant="error"
                  title="Could not clear the review"
                  description={resolveReviewError}
                />
              )}
              {data.required_confirmations.map((confirmation) => (
                <label className="task8-check-row" key={confirmation}>
                  <input
                    type="checkbox"
                    checked={selected.includes(confirmation)}
                    onChange={(event) =>
                      setSelected((current) =>
                        event.target.checked
                          ? [...current, confirmation]
                          : current.filter((item) => item !== confirmation),
                      )
                    }
                  />
                  <span>
                    Confirm {confirmation.toLowerCase().replaceAll("_", " ")}
                  </span>
                </label>
              ))}
              {requiresCardReturn && (
                <fieldset className="task8-fieldset">
                  <legend>Physical card return</legend>
                  <label className="task8-check-row">
                    <input
                      type="radio"
                      name="card-return"
                      checked={returned === true}
                      onChange={() => setReturned(true)}
                    />{" "}
                    <span>Returned</span>
                  </label>
                  <label className="task8-check-row">
                    <input
                      type="radio"
                      name="card-return"
                      checked={returned === false}
                      onChange={() => setReturned(false)}
                    />{" "}
                    <span>Not returned</span>
                  </label>
                </fieldset>
              )}
              <label className="task8-field">
                <span>Reason (optional)</span>
                <select
                  aria-label="Reason"
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                >
                  <option value="">No reason provided</option>
                  {PERSON_DELETION_REASONS.map((code) => (
                    <option key={code} value={code}>
                      {code.replaceAll("_", " ")}
                    </option>
                  ))}
                </select>
              </label>
              <label className="task8-check-row">
                <input
                  type="checkbox"
                  checked={confirmed}
                  onChange={(event) => setConfirmed(event.target.checked)}
                />{" "}
                <span>I understand this permanently deletes the record.</span>
              </label>
            </>
          )}
        </div>
        <DialogFooter className="task8-dialog-footer">
          {operationId && (
            <p className="task8-dialog-status" role="status">
              Deletion is pending physical purge.
            </p>
          )}
          {(deletion.error || retry.error) && (
            <InlineFeedback
              variant="error"
              title="Deletion request failed"
              description={
                operationId
                  ? "Deletion did not finish. Retry the physical purge below."
                  : "Deletion request failed before a purge operation was created. Retry the deletion request."
              }
            />
          )}
          <SimsActionButton
            type="button"
            className="btn btn-ghost"
            onClick={() => onOpenChange(false)}
          >
            Cancel
          </SimsActionButton>
          <SimsActionButton
            type="button"
            className="btn btn-danger"
            onClick={submit}
            disabled={!canSubmit}
          >
            {deletion.isPending
              ? "Deleting…"
              : deletion.error && !operationId
                ? "Retry deletion"
                : "Delete permanently"}
          </SimsActionButton>
          {operationId && (
            <SimsActionButton
              type="button"
              className="btn btn-ghost"
              onClick={() =>
                retry.mutate(operationId, { onSuccess: onComplete })
              }
              disabled={retry.isPending}
            >
              {retry.isPending ? "Retrying…" : "Retry purge"}
            </SimsActionButton>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default PersonDeleteDialog;
