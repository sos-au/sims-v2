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
import { DELETE_KINDS, actionResultText } from "./import-copy";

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
  onUndone?: (result: ActionResult) => void;
};

// An undo cannot itself be undone (the server refuses it).
const NOT_UNDOABLE = new Set(["UNDO", "UNDO_ACTION"]);

export function undoPermissions(kind: string): string[] {
  const needed = ["attendance_import.match"];
  // The server also asks for .delete to undo a restore.
  if (DELETE_KINDS.has(kind) || kind === "RESTORE") {
    needed.push("attendance_import.delete");
  }
  if (kind.startsWith("BULK_")) needed.push("attendance_import.bulk");
  return needed;
}

type Line = { text: string; tone?: "warning" };

function barLines(
  newer: ImportNotice | null,
  action: ImportAction | null,
  notice: ImportNotice | null,
): Line[] {
  if (newer) return [{ text: newer.text, tone: newer.tone }];
  if (!action) return [];
  const lines: Line[] = [
    { text: actionResultText(action, action.target_name ?? null) },
  ];
  if (notice?.actionId === action.id) {
    lines.push({ text: notice.text, tone: notice.tone });
  }
  return lines;
}

export function isUndoable(action: ImportAction): boolean {
  return (
    !NOT_UNDOABLE.has(action.kind) &&
    !action.undone_at &&
    !action.undo_of_action_id
  );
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

export function LastActionBar({ centreId, notice, onUndone }: Props) {
  const { canInCentre } = useCurrentUser();
  const { data: actions } = useImportActions(centreId);
  const undo = useUndoAction(centreId, onUndone);
  const newer = notice?.actionId === null ? notice : null;
  const action = newer ? null : (actions?.[0] ?? null);
  const lines = barLines(newer, action, notice);
  const Icon = lines[0]?.tone === "warning" ? TriangleAlert : CircleCheck;
  const canUndo =
    !!action &&
    isUndoable(action) &&
    undoPermissions(action.kind).every((p) => canInCentre(p, centreId));

  return (
    // The live region stays mounted while empty, so the first result is announced.
    <section
      className={
        lines.length > 0
          ? "import-last-action"
          : "import-last-action import-last-action--empty"
      }
      aria-label={lines.length > 0 ? "Last action" : undefined}
    >
      {lines.length > 0 && (
        <Icon
          className="import-last-action__icon"
          data-tone={lines[0].tone}
          aria-hidden="true"
        />
      )}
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
