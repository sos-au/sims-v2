"use client";

import * as React from "react";
import { TriangleAlert } from "lucide-react";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { normalizeApiError } from "@/lib/api-error";
import {
  type ActionResult,
  type SevadarCandidate,
  useBulkAssign,
  useBulkTag,
  useUndoRecords,
} from "@/lib/attendance-intake-api";
import { DeleteDialog } from "./delete-dialog";
import { FindSevadar } from "./find-sevadar";
import {
  assignWarningText,
  matchButtonText,
  nonActiveText,
  selectedText,
} from "./import-copy";

/** A ticked check-in, with its person's top suggestion for the assign warning. */
export type Picked = {
  record_id: string;
  row_version: number;
  person_key: string;
  top: string | null;
};

/** Which selection actions the user may take (each by its permission). */
export type SelectionAccess = { undo: boolean; bulk: boolean };

// Undo from the list view is one click (lead ruling); the server still stores a reason.
export const LIST_UNDO_REASON = "Undone from the list view";

const NO_ANSWER =
  "The server did not answer. Check the connection, then try again.";

type Done = (result: ActionResult) => void;

function refsOf(picked: readonly Picked[]) {
  return picked.map(({ record_id, row_version }) => ({
    record_id,
    row_version,
  }));
}

/** People whose top suggestion is a sevadar other than the chosen one. */
function suggestedElsewhere(picked: readonly Picked[], chosenId: string) {
  const people = new Set<string>();
  for (const row of picked) {
    if (row.top && row.top !== chosenId) people.add(row.person_key);
  }
  return people.size;
}

function useCommand(onDone: Done) {
  const [problem, setProblem] = React.useState<string | null>(null);
  const handlers = React.useMemo(
    () => ({
      onSuccess: (result: ActionResult) => {
        setProblem(null);
        onDone(result);
      },
      onError: (caught: unknown) =>
        setProblem(
          normalizeApiError(caught, {
            title: "The check-ins were not changed",
            description: NO_ANSWER,
          }).description,
        ),
    }),
    [onDone],
  );
  return { problem, setProblem, handlers };
}

function AssignPanel({
  centreId,
  picked,
  onClose,
  onDone,
}: {
  centreId: string;
  picked: readonly Picked[];
  onClose: () => void;
  onDone: Done;
}) {
  const [chosen, setChosen] = React.useState<SevadarCandidate | null>(null);
  const assign = useBulkAssign();
  const { problem, handlers } = useCommand(onDone);
  if (!chosen) {
    return (
      <FindSevadar centreId={centreId} onChoose={setChosen} onClose={onClose} />
    );
  }
  const elsewhere = suggestedElsewhere(picked, chosen.target_id);
  const notices = [
    elsewhere > 0 ? assignWarningText(elsewhere) : null,
    chosen.status !== "Active"
      ? nonActiveText(chosen.display_name, chosen.status)
      : null,
  ].filter((text): text is string => text !== null);
  return (
    <div className="import-assign">
      {notices.map((text) => (
        <p key={text} className="import-person__notice">
          <TriangleAlert aria-hidden="true" />
          {text}
        </p>
      ))}
      <div className="import-assign__buttons">
        <button
          type="button"
          className="btn btn-primary"
          disabled={assign.isPending}
          onClick={() =>
            assign.mutate(
              {
                centre_id: centreId,
                target_id: chosen.target_id,
                rows: refsOf(picked),
              },
              handlers,
            )
          }
        >
          {assign.isPending
            ? "Matching…"
            : matchButtonText(picked.length, chosen.display_name)}
        </button>
        <button type="button" className="btn btn-ghost" onClick={onClose}>
          Cancel
        </button>
      </div>
      {problem && (
        <InlineFeedback
          variant="error"
          title="The check-ins were not matched"
          description={problem}
        />
      )}
    </div>
  );
}

type Props = {
  centreId: string;
  picked: readonly Picked[];
  access: SelectionAccess;
  onDone: Done;
};

/** Undo selected and the two tag actions, each sent at once with the ticked rows. */
function useSelectionCommands(
  centreId: string,
  picked: readonly Picked[],
  onDone: Done,
) {
  const undo = useUndoRecords();
  const tag = useBulkTag();
  const { problem, handlers } = useCommand(onDone);
  return {
    problem,
    busy: undo.isPending || tag.isPending,
    undo: () =>
      undo.mutate(
        {
          centre_id: centreId,
          reason: LIST_UNDO_REASON,
          rows: refsOf(picked),
        },
        handlers,
      ),
    tag: (on: boolean) =>
      tag.mutate(
        {
          centre_id: centreId,
          likely_contractor: on,
          record_ids: picked.map((row) => row.record_id),
        },
        handlers,
      ),
  };
}

function ActionButton({
  label,
  disabled = false,
  expanded,
  onClick,
}: {
  label: string;
  disabled?: boolean;
  expanded?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      className="btn btn-ghost"
      disabled={disabled}
      aria-expanded={expanded}
      onClick={onClick}
    >
      {label}
    </button>
  );
}

function SelectionActions({
  centreId,
  picked,
  access,
  run,
  assigning,
  onAssign,
  onDone,
}: Props & {
  run: ReturnType<typeof useSelectionCommands>;
  assigning: boolean;
  onAssign: () => void;
}) {
  return (
    <div className="import-selection__actions">
      {access.undo && (
        <ActionButton
          label="Undo selected"
          disabled={run.busy}
          onClick={run.undo}
        />
      )}
      {access.bulk && (
        <ActionButton
          label="Assign to sevadar"
          expanded={assigning}
          onClick={onAssign}
        />
      )}
      <DeleteDialog
        centreId={centreId}
        rows={refsOf(picked)}
        personName={null}
        label="Delete"
        bulk
        onDone={onDone}
      />
      {access.bulk && (
        <>
          <ActionButton
            label="Mark as likely contractor"
            disabled={run.busy}
            onClick={() => run.tag(true)}
          />
          <ActionButton
            label="Clear tag"
            disabled={run.busy}
            onClick={() => run.tag(false)}
          />
        </>
      )}
    </div>
  );
}

export function SelectionBar(props: Props) {
  const { centreId, picked, onDone } = props;
  const [assigning, setAssigning] = React.useState(false);
  const run = useSelectionCommands(centreId, picked, onDone);
  return (
    <section className="import-selection" aria-label="Selected check-ins">
      <div className="import-selection__bar">
        <p className="import-selection__count" role="status">
          {selectedText(picked.length)}
        </p>
        <SelectionActions
          {...props}
          run={run}
          assigning={assigning}
          onAssign={() => setAssigning((open) => !open)}
        />
      </div>
      {assigning && (
        <AssignPanel
          centreId={centreId}
          picked={picked}
          onClose={() => setAssigning(false)}
          onDone={onDone}
        />
      )}
      {run.problem && (
        <InlineFeedback
          variant="error"
          title="The check-ins were not changed"
          description={run.problem}
        />
      )}
    </section>
  );
}
