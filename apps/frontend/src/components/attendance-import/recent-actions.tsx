"use client";

import * as React from "react";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { normalizeApiError } from "@/lib/api-error";
import {
  type ActionResult,
  type ImportAction,
  useImportActions,
  useUndoImportAction,
} from "@/lib/attendance-intake-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  NO_RECENT_ACTIONS,
  actionResultText,
  skippedText,
} from "./import-copy";
import { isUndoable, undoPermissions } from "./last-action-bar";

type Props = {
  centreId: string;
  onUndone?: (result: ActionResult) => void;
};

type Note = { actionId: string; text: string; tone?: "error" };

/**
 * Undo of each recent action. The action read cannot tell when every row was
 * already undone one by one, so an undo that changed nothing drops that
 * action's Undo for this session and says why.
 */
function useListUndo(centreId: string, onUndone: Props["onUndone"]) {
  const undo = useUndoImportAction();
  const [spent, setSpent] = React.useState<Set<string>>(new Set());
  const [note, setNote] = React.useState<Note | null>(null);

  function run(action: ImportAction) {
    setNote(null);
    undo.mutate(
      { centreId, actionId: action.id },
      {
        onSuccess: (result) => {
          onUndone?.(result);
          if (result.action_id) return;
          setSpent((ids) => new Set(ids).add(action.id));
          const text =
            skippedText(result.skipped ?? []) ||
            actionResultText({ kind: "UNDO_ACTION", counts: {} }, null);
          setNote({ actionId: action.id, text });
        },
        onError: (caught) =>
          setNote({
            actionId: action.id,
            tone: "error",
            text: normalizeApiError(caught, {
              title: "Undo was not done",
              description:
                "The server did not answer. Check the connection, then try again.",
            }).description,
          }),
      },
    );
  }

  return { run, spent, note, pending: undo.isPending };
}

function ActionItem({
  action,
  canUndo,
  pending,
  note,
  onUndo,
}: {
  action: ImportAction;
  canUndo: boolean;
  pending: boolean;
  note: Note | null;
  onUndo: () => void;
}) {
  return (
    <li className="import-recent__item">
      <p>{actionResultText(action, action.target_name ?? null)}</p>
      {action.undone_at && (
        <span className="import-recent__undone">Undone</span>
      )}
      {canUndo && (
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          disabled={pending}
          onClick={onUndo}
        >
          Undo
        </button>
      )}
      {note?.tone === "error" && (
        <InlineFeedback
          className="import-recent__note"
          variant="error"
          title="Undo was not done"
          description={note.text}
        />
      )}
      {note && note.tone !== "error" && (
        <p className="import-recent__note">{note.text}</p>
      )}
    </li>
  );
}

function ActionList({ id, centreId, onUndone }: Props & { id: string }) {
  const { canInCentre } = useCurrentUser();
  const { data: actions, isLoading } = useImportActions(centreId);
  const undo = useListUndo(centreId, onUndone);
  if (isLoading) {
    return (
      <p id={id} className="import-message" role="status">
        Loading recent actions…
      </p>
    );
  }
  if (!actions || actions.length === 0) {
    return (
      <p id={id} className="import-message">
        {NO_RECENT_ACTIONS}
      </p>
    );
  }
  return (
    <ul id={id} className="import-recent" aria-label="Recent actions">
      {actions.map((action) => (
        <ActionItem
          key={action.id}
          action={action}
          canUndo={
            isUndoable(action) &&
            !undo.spent.has(action.id) &&
            undoPermissions(action.kind).every((p) => canInCentre(p, centreId))
          }
          pending={undo.pending}
          note={undo.note?.actionId === action.id ? undo.note : null}
          onUndo={() => undo.run(action)}
        />
      ))}
    </ul>
  );
}

/** The user's own recent actions in words, each with Undo while it can still undo. */
export function RecentActions({ centreId, onUndone }: Props) {
  const id = React.useId();
  const [open, setOpen] = React.useState(false);
  return (
    <>
      <button
        type="button"
        className="btn btn-ghost"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen((shown) => !shown)}
      >
        Recent actions
      </button>
      {open && <ActionList id={id} centreId={centreId} onUndone={onUndone} />}
    </>
  );
}
