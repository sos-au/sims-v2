"use client";

import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
} from "@/components/ui/material-controls";
import * as React from "react";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { normalizeApiError } from "@/lib/api-error";
import {
  type AcceptClearItem,
  type ActionResult,
  useAcceptClearPreview,
  useApplyAcceptClear,
} from "@/lib/attendance-intake-api";
import { useImportCan } from "@/lib/hooks/use-import-can";
import {
  NOT_SUPPLIED,
  acceptClearApplyText,
  acceptClearButtonText,
  checkInsText,
  personNameText,
  reasonsText,
} from "./import-copy";
import { CellLabel } from "./person-check-ins";
import { MissingContact, ReasonWords } from "./reason-words";
import { SevadarCentre, SevadarName } from "./sevadar-name";

type Props = {
  /** People the summary counts as clear; 0 until the threshold is set (spec 7.5). */
  bulkPeople: number;
  onActed: (result: ActionResult) => void;
};

const NO_ANSWER =
  "The server did not answer. Check the connection, then try again.";

const HEADS = {
  typed: "What they typed",
  suggestion: "Suggestion",
  count: "Check-ins",
} as const;

function TypedText({ item }: { item: AcceptClearItem }) {
  return (
    <span>
      {personNameText(item)} ·{" "}
      {item.mobile || <MissingContact text={NOT_SUPPLIED} />}
    </span>
  );
}

function ReviewRow({
  item,
  ticked,
  onTick,
}: {
  item: AcceptClearItem;
  ticked: boolean;
  onTick: (on: boolean) => void;
}) {
  const reasons = reasonsText(item.signals ?? []);
  return (
    <tr>
      <td className="import-checkins__select">
        <input
          type="checkbox"
          aria-label={`Match ${personNameText(item)} to ${item.display_name}`}
          checked={ticked}
          onChange={(event) => onTick(event.target.checked)}
        />
      </td>
      <td className="import-review__typed">
        <CellLabel text={HEADS.typed} />
        <TypedText item={item} />
      </td>
      <td className="import-review__suggestion">
        <CellLabel text={HEADS.suggestion} />
        <span className="import-review__name">
          <SevadarName name={item.display_name} reference={item.human_ref} />
        </span>
        <SevadarCentre name={item.centre_name} />
        <ReasonWords reasons={reasons} />
      </td>
      <td className="import-review__count">
        <CellLabel text={HEADS.count} />
        <span>{checkInsText(item.rows.length)}</span>
      </td>
    </tr>
  );
}

type ListProps = {
  items: AcceptClearItem[];
  onClose: () => void;
  onActed: Props["onActed"];
};

/** Which people stay ticked, and the one bulk match of those people. */
function useClearApply({ items, onClose, onActed }: ListProps) {
  const apply = useApplyAcceptClear();
  const [off, setOff] = React.useState<Set<string>>(new Set());
  const [problem, setProblem] = React.useState<string | null>(null);
  const chosen = items.filter((item) => !off.has(item.person_key));
  return {
    off,
    problem,
    pending: apply.isPending,
    chosen,
    rows: chosen.reduce((sum, item) => sum + item.rows.length, 0),
    tick: (key: string, on: boolean) =>
      setOff((current) => {
        const next = new Set(current);
        if (on) next.delete(key);
        else next.add(key);
        return next;
      }),
    confirm: () => {
      setProblem(null);
      apply.mutate(
        { items: chosen },
        {
          onSuccess: (result) => {
            onClose();
            onActed(result);
          },
          onError: (caught) =>
            setProblem(
              normalizeApiError(caught, {
                title: "The clear matches were not made",
                description: NO_ANSWER,
              }).description,
            ),
        },
      );
    },
  };
}

function ReviewTable({
  items,
  off,
  onTick,
}: {
  items: AcceptClearItem[];
  off: Set<string>;
  onTick: (key: string, on: boolean) => void;
}) {
  return (
    <div className="import-checkins import-checkins--stack">
      <SimsRecordsTable>
        <thead>
          <tr>
            <th scope="col">
              <span className="sr-only">Match</span>
            </th>
            <th scope="col">{HEADS.typed}</th>
            <th scope="col">{HEADS.suggestion}</th>
            <th scope="col">{HEADS.count}</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <ReviewRow
              key={item.person_key}
              item={item}
              ticked={!off.has(item.person_key)}
              onTick={(on) => onTick(item.person_key, on)}
            />
          ))}
        </tbody>
      </SimsRecordsTable>
    </div>
  );
}

function ReviewList(props: ListProps) {
  const headingId = React.useId();
  const clear = useClearApply(props);
  return (
    <section className="import-review" aria-labelledby={headingId}>
      <h2 id={headingId}>Accept clear matches</h2>
      <ReviewTable items={props.items} off={clear.off} onTick={clear.tick} />
      <div className="import-review__buttons">
        <SimsActionButton
          type="button"
          className="btn btn-primary"
          disabled={clear.chosen.length === 0 || clear.pending}
          onClick={clear.confirm}
        >
          {clear.pending
            ? "Matching…"
            : acceptClearApplyText(clear.chosen.length, clear.rows)}
        </SimsActionButton>
        <SimsActionButton
          type="button"
          className="btn btn-ghost"
          onClick={props.onClose}
        >
          Cancel
        </SimsActionButton>
      </div>
      {clear.problem && (
        <InlineFeedback
          variant="error"
          title="The clear matches were not made"
          description={clear.problem}
        />
      )}
    </section>
  );
}

/**
 * "Accept clear matches" opens a review list, never a direct action (spec 10.8).
 * Button and panel come back apart so the page can open the panel below the
 * whole row of buttons.
 */
export function useAcceptClearReview({ bulkPeople, onActed }: Props): {
  button: React.ReactNode;
  panel: React.ReactNode;
} {
  const can = useImportCan();
  const preview = useAcceptClearPreview();
  const [items, setItems] = React.useState<AcceptClearItem[] | null>(null);
  const [refused, setRefused] = React.useState(false);
  const [problem, setProblem] = React.useState<string | null>(null);

  function open() {
    setProblem(null);
    preview.mutate(undefined, {
      onSuccess: (found) => setItems(found),
      onError: (caught) => {
        const error = normalizeApiError(caught, {
          title: "The clear matches were not loaded",
          description: NO_ANSWER,
        });
        // 409: the safety threshold is not set, so the action is not offered.
        if (error.status === 409) setRefused(true);
        else setProblem(error.description);
      },
    });
  }

  const hidden = !can("attendance_import.bulk") || refused || bulkPeople === 0;
  if (hidden) return { button: null, panel: null };
  const button = (
    <SimsActionButton
      type="button"
      className="btn btn-ghost"
      aria-expanded={items !== null}
      disabled={preview.isPending}
      onClick={open}
    >
      {acceptClearButtonText(bulkPeople)}
    </SimsActionButton>
  );
  const panel = (
    <>
      {problem && (
        <InlineFeedback
          variant="error"
          title="The clear matches were not loaded"
          description={problem}
        />
      )}
      {items && (
        <ReviewList
          items={items}
          onClose={() => setItems(null)}
          onActed={onActed}
        />
      )}
    </>
  );
  return { button, panel };
}
