"use client";

import * as React from "react";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { normalizeApiError } from "@/lib/api-error";
import {
  type AcceptClearItem,
  type ActionResult,
  useAcceptClearPreview,
  useApplyAcceptClear,
} from "@/lib/attendance-intake-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  NOT_SUPPLIED,
  acceptClearApplyText,
  acceptClearButtonText,
  checkInsText,
  personNameText,
  reasonsText,
} from "./import-copy";

type Props = {
  centreId: string;
  /** People the summary counts as clear; 0 until the threshold is set (spec 7.5). */
  bulkPeople: number;
  onActed: (result: ActionResult) => void;
};

const NO_ANSWER =
  "The server did not answer. Check the connection, then try again.";

function typedText(item: AcceptClearItem): string {
  return `${personNameText(item)} · ${item.mobile || NOT_SUPPLIED}`;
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
      <td>{typedText(item)}</td>
      <td>
        <span className="import-review__name">{item.display_name}</span>
        {reasons.length > 0 && (
          <span className="import-choice__reasons">{reasons.join(" · ")}</span>
        )}
      </td>
      <td>{checkInsText(item.rows.length)}</td>
    </tr>
  );
}

type ListProps = {
  centreId: string;
  items: AcceptClearItem[];
  onClose: () => void;
  onActed: Props["onActed"];
};

/** Which people stay ticked, and the one bulk match of those people. */
function useClearApply({ centreId, items, onClose, onActed }: ListProps) {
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
        { centre_id: centreId, items: chosen },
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
    <div className="import-checkins">
      <table>
        <thead>
          <tr>
            <th scope="col">
              <span className="sr-only">Match</span>
            </th>
            <th scope="col">What they typed</th>
            <th scope="col">Suggestion</th>
            <th scope="col">Check-ins</th>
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
      </table>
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
        <button
          type="button"
          className="btn btn-primary"
          disabled={clear.chosen.length === 0 || clear.pending}
          onClick={clear.confirm}
        >
          {clear.pending
            ? "Matching…"
            : acceptClearApplyText(clear.chosen.length, clear.rows)}
        </button>
        <button type="button" className="btn btn-ghost" onClick={props.onClose}>
          Cancel
        </button>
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

/** "Accept clear matches" opens a review list, never a direct action (spec 10.8). */
export function AcceptClearReview({ centreId, bulkPeople, onActed }: Props) {
  const { canInCentre } = useCurrentUser();
  const preview = useAcceptClearPreview();
  const [items, setItems] = React.useState<AcceptClearItem[] | null>(null);
  const [refused, setRefused] = React.useState(false);
  const [problem, setProblem] = React.useState<string | null>(null);
  if (!canInCentre("attendance_import.bulk", centreId)) return null;

  function open() {
    setProblem(null);
    preview.mutate(
      { centre_id: centreId },
      {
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
      },
    );
  }

  if (refused) return null;
  if (bulkPeople === 0) return null;
  return (
    <>
      <button
        type="button"
        className="btn btn-ghost"
        aria-expanded={items !== null}
        disabled={preview.isPending}
        onClick={open}
      >
        {acceptClearButtonText(bulkPeople)}
      </button>
      {problem && (
        <InlineFeedback
          variant="error"
          title="The clear matches were not loaded"
          description={problem}
        />
      )}
      {items && (
        <ReviewList
          centreId={centreId}
          items={items}
          onClose={() => setItems(null)}
          onActed={onActed}
        />
      )}
    </>
  );
}
