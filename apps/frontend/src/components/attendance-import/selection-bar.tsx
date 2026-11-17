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
  NOTHING_TO_ASSIGN,
  assignWarningText,
  matchButtonText,
  nonActiveText,
  selectedText,
} from "./import-copy";

/** Where a ticked check-in stands, when it was ticked in the opened list. */
export type PickedKind = "matched" | "review" | "other";

/**
 * A ticked check-in. A row ticked with its whole person has no known state
 * (kind null); that person's counts then bound how many are matched or to review.
 */
export type Picked = {
  record_id: string;
  row_version: number;
  person_key: string;
  top: string | null;
  kind: PickedKind | null;
  person: Record<"matched" | "review", number>;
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

/** Ticked check-ins of one kind: known rows, plus unknown rows up to their person's count. */
export function countOf(
  picked: readonly Picked[],
  kind: "matched" | "review",
): number {
  const people = new Map<
    string,
    { known: number; unknown: number; cap: number }
  >();
  for (const row of picked) {
    const entry = people.get(row.person_key) ?? {
      known: 0,
      unknown: 0,
      cap: row.person[kind],
    };
    if (row.kind === kind) entry.known += 1;
    if (row.kind === null) entry.unknown += 1;
    people.set(row.person_key, entry);
  }
  let total = 0;
  for (const { known, unknown, cap } of people.values()) {
    total += known + Math.min(unknown, Math.max(cap - known, 0));
  }
  return total;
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

/** Why the confirm step may not do what the operator expects, in plain words. */
function assignNotices(
  picked: readonly Picked[],
  chosen: SevadarCandidate,
  waiting: number,
): string[] {
  const elsewhere = suggestedElsewhere(picked, chosen.target_id);
  return [
    waiting === 0 ? NOTHING_TO_ASSIGN : null,
    elsewhere > 0 ? assignWarningText(elsewhere) : null,
    chosen.status !== "Active"
      ? nonActiveText(chosen.display_name, chosen.status)
      : null,
  ].filter((text): text is string => text !== null);
}

/** The confirm step: only check-ins still to review are counted and sent. */
function AssignConfirm({
  centreId,
  picked,
  chosen,
  onClose,
  onDone,
}: {
  centreId: string;
  picked: readonly Picked[];
  chosen: SevadarCandidate;
  onClose: () => void;
  onDone: Done;
}) {
  const assign = useBulkAssign();
  const { problem, handlers } = useCommand(onDone);
  const waiting = countOf(picked, "review");
  const notices = assignNotices(picked, chosen, waiting);
  // Rows known to be matched or closed would only come back as skipped.
  const rows = refsOf(
    picked.filter((row) => row.kind !== "matched" && row.kind !== "other"),
  );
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
          disabled={assign.isPending || waiting === 0}
          onClick={() =>
            assign.mutate(
              { centre_id: centreId, target_id: chosen.target_id, rows },
              handlers,
            )
          }
        >
          {assign.isPending
            ? "Matching…"
            : matchButtonText(waiting, chosen.display_name)}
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

function AssignPanel(props: {
  centreId: string;
  picked: readonly Picked[];
  onClose: () => void;
  onDone: Done;
}) {
  const [chosen, setChosen] = React.useState<SevadarCandidate | null>(null);
  if (!chosen) {
    return (
      <FindSevadar
        centreId={props.centreId}
        onChoose={setChosen}
        onClose={props.onClose}
      />
    );
  }
  return <AssignConfirm {...props} chosen={chosen} />;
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
        matched={countOf(picked, "matched")}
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
