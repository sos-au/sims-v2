"use client";

import * as React from "react";
import { CircleCheck, TriangleAlert } from "lucide-react";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { normalizeApiError } from "@/lib/api-error";
import {
  type ActionResult,
  type ImportAction,
  useImportActions,
  useUndoImportAction,
} from "@/lib/attendance-intake-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { useSevadar } from "@/lib/people-api";
import { actionResultText } from "./import-copy";

/** A result the server's action list cannot hold: skipped rows, or a step that writes no action. */
export type ImportNotice = {
  text: string;
  actionId: string | null;
  // Skipped check-ins need a look; other notices are plain results.
  tone?: "warning";
};

type Props = {
  centreId: string;
  notice: ImportNotice | null;
  /** Sevadar names already on screen, so a fresh result needs no lookup. */
  names?: Record<string, string>;
  onUndone?: (result: ActionResult) => void;
};

// An undo cannot itself be undone (the server refuses it).
const NOT_UNDOABLE = new Set(["UNDO", "UNDO_ACTION"]);
const DELETE_KINDS = new Set(["DELETE", "BULK_DELETE", "RESTORE"]);

function undoPermissions(kind: string): string[] {
  const needed = ["attendance_import.match"];
  if (DELETE_KINDS.has(kind)) needed.push("attendance_import.delete");
  if (kind.startsWith("BULK_")) needed.push("attendance_import.bulk");
  return needed;
}

type Line = { text: string; tone?: "warning" };

function barLines(
  newer: ImportNotice | null,
  action: ImportAction | null,
  notice: ImportNotice | null,
  name: string | null,
): Line[] {
  if (newer) return [{ text: newer.text, tone: newer.tone }];
  const lines: Line[] = [{ text: actionResultText(action!, name) }];
  if (action && notice?.actionId === action.id) {
    lines.push({ text: notice.text, tone: notice.tone });
  }
  return lines;
}

function isUndoable(action: ImportAction): boolean {
  return (
    !NOT_UNDOABLE.has(action.kind) &&
    !action.undone_at &&
    !action.undo_of_action_id
  );
}

function useTargetName(
  action: ImportAction | null,
  names: Record<string, string>,
) {
  const targetId = action?.target_id ?? undefined;
  const known = targetId ? names[targetId] : undefined;
  const sevadar = useSevadar(known ? undefined : targetId);
  const fetched = [sevadar.data?.first_name, sevadar.data?.last_name]
    .filter(Boolean)
    .join(" ");
  return {
    name: known ?? (fetched || null),
    waiting: !known && !!targetId && !!sevadar.isLoading,
  };
}

function useUndoAction(
  centreId: string,
  onUndone?: (result: ActionResult) => void,
) {
  const undo = useUndoImportAction();
  const [error, setError] = React.useState<{
    actionId: string;
    text: string;
  } | null>(null);

  function run(target: ImportAction) {
    setError(null);
    undo.mutate(
      { centreId, actionId: target.id },
      {
        onSuccess: (result) => onUndone?.(result),
        onError: (caught) =>
          setError({
            actionId: target.id,
            text: normalizeApiError(caught, {
              title: "Undo was not done",
              description:
                "The server did not answer. Check the connection, then try again.",
            }).description,
          }),
      },
    );
  }

  return { run, error, pending: undo.isPending };
}

export function LastActionBar({
  centreId,
  notice,
  names = {},
  onUndone,
}: Props) {
  const { canInCentre } = useCurrentUser();
  const { data: actions } = useImportActions(centreId);
  const undo = useUndoAction(centreId, onUndone);
  const newer = notice?.actionId === null ? notice : null;
  const action = newer ? null : (actions?.[0] ?? null);
  const { name, waiting } = useTargetName(action, names);

  if (waiting || (!newer && !action)) return null;
  const lines = barLines(newer, action, notice, name);
  const Icon = lines[0].tone === "warning" ? TriangleAlert : CircleCheck;
  const canUndo =
    !!action &&
    isUndoable(action) &&
    undoPermissions(action.kind).every((p) => canInCentre(p, centreId));

  return (
    <section className="import-last-action" aria-label="Last action">
      <Icon
        className="import-last-action__icon"
        data-tone={lines[0].tone}
        aria-hidden="true"
      />
      <div className="import-last-action__text" role="status">
        {lines.map((line) => (
          <p key={line.text} data-tone={line.tone}>
            {line.text}
          </p>
        ))}
      </div>
      {canUndo && (
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          disabled={undo.pending}
          onClick={() => undo.run(action)}
        >
          {undo.pending ? "Undoing…" : "Undo"}
        </button>
      )}
      {undo.error && undo.error.actionId === action?.id && (
        <InlineFeedback
          className="import-last-action__error"
          variant="error"
          title="Undo was not done"
          description={undo.error.text}
        />
      )}
    </section>
  );
}
