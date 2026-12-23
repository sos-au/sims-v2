"use client";

import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import * as React from "react";
import { feedback } from "@/lib/feedback";
import { normalizeApiError } from "@/lib/api-error";
import { Can } from "@/components/can";
import { useTransitionTemporaryCard } from "@/lib/attendance-intake-api";
import { useIssueTemporaryCard } from "@/lib/temporary-subjects-api";

export function TemporarySubjectRow({
  centreId,
  subject,
  eventId,
  sessionKey,
}: {
  centreId: string | null;
  eventId: string;
  sessionKey: string;
  subject: {
    id: string;
    first_name?: string | null;
    last_name?: string | null;
    active_card_code?: string | null;
    active_card_assignment_id?: string | null;
  };
}) {
  const issue = useIssueTemporaryCard(subject.id);
  const transition = useTransitionTemporaryCard();
  const issueKeys = React.useRef(new Map<string, string>());
  const issueScope = `${subject.id}:${centreId ?? ""}:${eventId.trim()}:${sessionKey.trim()}`;
  const name =
    [subject.first_name, subject.last_name].filter(Boolean).join(" ") ||
    "Unnamed subject";
  return (
    <div className="candidate-row">
      <span>
        <strong>{name}</strong>
        <small>
          {subject.active_card_code
            ? `Card ${subject.active_card_code}`
            : "No card"}
        </small>
      </span>
      <Can permission="temporary_profile.write" centreId={centreId}>
        {!subject.active_card_code && (
          <SimsActionButton
            className="btn btn-ghost"
            disabled={issue.isPending || !eventId.trim() || !sessionKey.trim()}
            onClick={() => {
              if (!centreId) return;
              const idempotencyKey =
                issueKeys.current.get(issueScope) ?? crypto.randomUUID();
              issueKeys.current.set(issueScope, idempotencyKey);
              issue.mutate(
                {
                  centre_id: centreId,
                  event_id: eventId.trim(),
                  session_key: sessionKey.trim(),
                  idempotency_key: idempotencyKey,
                },
                {
                  onSuccess: (data) => {
                    issueKeys.current.delete(issueScope);
                    feedback.success(`Card ${data.display_code} issued`);
                  },
                  onError: (error) => {
                    const normalized = normalizeApiError(error, {
                      title: "Could not issue card",
                      description: "Try again.",
                    });
                    if (normalized.status === 409) {
                      issueKeys.current.delete(issueScope);
                    }
                    feedback.error({
                      title: normalized.title,
                      description: normalized.description,
                    });
                  },
                },
              );
            }}
          >
            Issue
          </SimsActionButton>
        )}
        {subject.active_card_assignment_id && (
          <SimsActionButton
            className="btn btn-ghost"
            disabled={transition.isPending}
            onClick={() =>
              centreId &&
              transition.mutate(
                {
                  assignmentId: subject.active_card_assignment_id!,
                  centreId,
                  transition: "RETURN",
                },
                {
                  onSuccess: () => feedback.success("Card returned"),
                  onError: (error) =>
                    feedback.errorFrom(error, {
                      title: "Could not return card",
                      description: "Try again.",
                    }),
                },
              )
            }
          >
            Return
          </SimsActionButton>
        )}
      </Can>
    </div>
  );
}
