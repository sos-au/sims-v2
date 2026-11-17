"use client";

import * as React from "react";
import { ChevronDown, TriangleAlert } from "lucide-react";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { normalizeApiError } from "@/lib/api-error";
import {
  type ActionResult,
  useMatchPerson,
  useTagRecords,
} from "@/lib/attendance-intake-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { DeleteDialog } from "./delete-dialog";
import { FindSevadar } from "./find-sevadar";
import {
  type Candidate,
  NOT_SUPPLIED,
  NO_CONTACT,
  NO_SUGGESTIONS_TEXT,
  type PersonGroup,
  checkInRangeText,
  correctedText,
  matchButtonText,
  nonActiveText,
  personCounterText,
  reasonsText,
  taggedText,
} from "./import-copy";
import { PersonCheckIns } from "./person-check-ins";
import { ProfileLink } from "./profile-link";
import { SevadarStatus } from "./sevadar-status";

const SHOWN_SUGGESTIONS = 3;

type Props = {
  centreId: string;
  person: PersonGroup;
  /** Place in the queue; absent for a person opened from the list view. */
  position?: number;
  total?: number;
  /** The likely-contractor view adds its two actions (spec 10.9). */
  contractor?: boolean;
  onSkip: () => void;
  onActed: (result: ActionResult) => void;
  /** Receives the "Who is this?" heading, so the page can move focus to it. */
  headingRef?: React.Ref<HTMLHeadingElement>;
};

function typedName(person: PersonGroup): string {
  return (
    [person.first_name, person.last_name].filter(Boolean).join(" ") ||
    "this person"
  );
}

function Typed({
  label,
  value,
  corrected,
}: {
  label: string;
  value: string | null | undefined;
  corrected?: string;
}) {
  return (
    <div className="import-typed__row">
      <dt>{label}</dt>
      <dd>
        <span data-empty={value ? undefined : true}>
          {value || NOT_SUPPLIED}
        </span>
        {corrected && (
          <span className="import-typed__corrected">
            {correctedText(corrected)}
          </span>
        )}
      </dd>
    </div>
  );
}

function TypedValues({ person }: { person: PersonGroup }) {
  const headingId = React.useId();
  const fixed = person.corrected;
  return (
    <section className="import-person__part" aria-labelledby={headingId}>
      <h3 id={headingId}>What they typed</h3>
      <dl className="import-typed">
        <Typed
          label="First name"
          value={person.first_name}
          corrected={fixed.first_name}
        />
        <Typed
          label="Last name"
          value={person.last_name}
          corrected={fixed.last_name}
        />
        <Typed label="Mobile" value={person.mobile} corrected={fixed.mobile} />
        <Typed label="Email" value={person.email} corrected={fixed.email} />
        <Typed
          label="Visitor status"
          value={person.visitor_statuses.join(", ")}
        />
        <Typed label="Company name" value={person.company_names.join(", ")} />
      </dl>
    </section>
  );
}

function CheckInSummary({
  centreId,
  person,
}: {
  centreId: string;
  person: PersonGroup;
}) {
  const headingId = React.useId();
  const listId = React.useId();
  const [open, setOpen] = React.useState(false);
  const range = checkInRangeText(
    person.row_count,
    person.first_event_time,
    person.last_event_time,
  );
  return (
    <section className="import-person__part" aria-labelledby={headingId}>
      <h3 id={headingId}>Their check-ins</h3>
      <p className="import-person__range">
        <span>{range}</span>
        <button
          type="button"
          className="import-link-button"
          aria-expanded={open}
          aria-controls={listId}
          onClick={() => setOpen((shown) => !shown)}
        >
          See all
          <ChevronDown aria-hidden="true" data-open={open} />
        </button>
      </p>
      {person.tagged_count > 0 && (
        <p className="import-person__note">{taggedText(person.tagged_count)}</p>
      )}
      {open && (
        <PersonCheckIns
          id={listId}
          centreId={centreId}
          personKey={person.person_key}
        />
      )}
    </section>
  );
}

function ChoiceText({ id, choice }: { id?: string; choice: Candidate }) {
  const reasons = reasonsText(choice.signals);
  const contact = [choice.mobile, choice.email].filter(Boolean).join(" · ");
  return (
    <span id={id} className="import-choice__body">
      <span className="import-choice__name">
        <strong>{choice.display_name}</strong>
        <SevadarStatus status={choice.status} />
      </span>
      <span className="import-choice__contact">{contact || NO_CONTACT}</span>
      {reasons.length > 0 && (
        <span className="import-choice__reasons">{reasons.join(" · ")}</span>
      )}
    </span>
  );
}

/** One suggestion; the radio is named by the text alone, not by the profile link. */
function Choice({
  name,
  choice,
  index,
  chosen,
  interactive,
  profiles,
  onChoose,
}: {
  name: string;
  choice: Candidate;
  index: number;
  chosen: boolean;
  interactive: boolean;
  profiles: boolean;
  onChoose: (id: string) => void;
}) {
  const textId = React.useId();
  const main = (
    <span className="import-choice__main">
      <ChoiceText id={textId} choice={choice} />
      {profiles && (
        <ProfileLink id={choice.target_id} name={choice.display_name} />
      )}
    </span>
  );
  if (!interactive) return <div className="import-choice">{main}</div>;
  return (
    <label className="import-choice" data-chosen={chosen}>
      <input
        type="radio"
        name={name}
        value={choice.target_id}
        checked={chosen}
        aria-labelledby={textId}
        aria-keyshortcuts={index < 9 ? String(index + 1) : undefined}
        onChange={() => onChoose(choice.target_id)}
      />
      {index < 9 && <kbd aria-hidden="true">{index + 1}</kbd>}
      {main}
    </label>
  );
}

function Suggestions({
  name,
  choices,
  chosenId,
  interactive,
  profiles,
  hidden,
  onChoose,
  onShowMore,
}: {
  name: string;
  choices: Candidate[];
  chosenId: string | null;
  interactive: boolean;
  profiles: boolean;
  hidden: number;
  onChoose: (id: string) => void;
  onShowMore: () => void;
}) {
  return (
    <fieldset className="import-suggestions">
      <legend>Suggestions</legend>
      {choices.length === 0 && (
        <p className="import-person__note">{NO_SUGGESTIONS_TEXT}</p>
      )}
      {choices.map((choice, index) => (
        <Choice
          key={choice.target_id}
          name={name}
          choice={choice}
          index={index}
          chosen={choice.target_id === chosenId}
          interactive={interactive}
          profiles={profiles}
          onChoose={onChoose}
        />
      ))}
      {hidden > 0 && (
        <button
          type="button"
          className="import-link-button"
          onClick={onShowMore}
        >
          Show more suggestions
        </button>
      )}
    </fieldset>
  );
}

function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable || target.closest('[role="dialog"]')) {
    return true;
  }
  if (target instanceof HTMLInputElement) return target.type !== "radio";
  return (
    target instanceof HTMLTextAreaElement || target instanceof HTMLSelectElement
  );
}

// Enter on a button or link keeps its own meaning.
function ownsEnter(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLElement &&
    target.closest("button, a, summary") !== null
  );
}

/** Number keys choose a suggestion; Enter matches (spec 10.11). */
function useChoiceKeys(
  enabled: boolean,
  choices: Candidate[],
  onChoose: (id: string) => void,
  onSubmit: () => void,
) {
  React.useEffect(() => {
    if (!enabled) return;
    function onKey(event: KeyboardEvent) {
      if (event.defaultPrevented || event.altKey || event.ctrlKey) return;
      if (event.metaKey || isTyping(event.target)) return;
      const index = Number(event.key) - 1;
      if (/^[1-9]$/.test(event.key) && index < choices.length) {
        event.preventDefault();
        onChoose(choices[index].target_id);
      } else if (event.key === "Enter" && !ownsEnter(event.target)) {
        event.preventDefault();
        onSubmit();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [enabled, choices, onChoose, onSubmit]);
}

/** The visible choices; a clear suggestion starts chosen, a searched sevadar goes first. */
function useChoiceState(person: PersonGroup) {
  const [chosenId, setChosenId] = React.useState<string | null>(
    person.clear ? (person.candidates[0]?.target_id ?? null) : null,
  );
  const [found, setFound] = React.useState<Candidate | null>(null);
  const [all, setAll] = React.useState(false);
  const { choices, hidden } = React.useMemo(() => {
    const shown = all
      ? person.candidates
      : person.candidates.slice(0, SHOWN_SUGGESTIONS);
    const visible = found
      ? [found, ...shown.filter((c) => c.target_id !== found.target_id)]
      : shown;
    return {
      choices: visible,
      hidden: person.candidates.length - shown.length,
    };
  }, [person.candidates, found, all]);
  const chosen =
    [found, ...person.candidates].find((c) => c?.target_id === chosenId) ??
    null;
  return {
    choices,
    hidden,
    chosen,
    chosenId,
    setChosenId,
    showAll: () => setAll(true),
    pickFound: (sevadar: Candidate) => {
      setFound(sevadar);
      setChosenId(sevadar.target_id);
    },
  };
}

function useMatchSubmit(
  centreId: string,
  person: PersonGroup,
  chosen: Candidate | null,
  onActed: (result: ActionResult) => void,
) {
  const match = useMatchPerson();
  const [problem, setProblem] = React.useState<string | null>(null);
  const submit = React.useCallback(() => {
    if (!chosen || match.isPending) return;
    setProblem(null);
    match.mutate(
      {
        centre_id: centreId,
        person_key: person.person_key,
        target_id: chosen.target_id,
        rows: person.rows,
      },
      {
        onSuccess: (result) => onActed(result),
        onError: (caught) =>
          setProblem(
            normalizeApiError(caught, {
              title: "The check-ins were not matched",
              description:
                "The server did not answer. Check the connection, then try again.",
            }).description,
          ),
      },
    );
  }, [centreId, chosen, match, onActed, person.person_key, person.rows]);
  return { submit, problem, pending: match.isPending };
}

/** Clears the likely-contractor tag on the person's check-ins. */
function useMoveToReview(
  centreId: string,
  person: PersonGroup,
  onActed: (result: ActionResult) => void,
) {
  const tag = useTagRecords();
  const [problem, setProblem] = React.useState<string | null>(null);

  function moveToReview() {
    setProblem(null);
    tag.mutate(
      {
        centre_id: centreId,
        likely_contractor: false,
        record_ids: person.rows.map((row) => row.record_id),
      },
      {
        onSuccess: (result) => onActed(result),
        onError: (caught) =>
          setProblem(
            normalizeApiError(caught, {
              title: "The check-ins were not moved to review",
              description:
                "The server did not answer. Check the connection, then try again.",
            }).description,
          ),
      },
    );
  }

  return { moveToReview, problem, pending: tag.isPending };
}

/** "Not a contractor: move to review" (clears the tag) and "Delete: contractor". */
function ContractorActions({
  centreId,
  person,
  canMatch,
  onActed,
}: {
  centreId: string;
  person: PersonGroup;
  canMatch: boolean;
  onActed: (result: ActionResult) => void;
}) {
  const { moveToReview, problem, pending } = useMoveToReview(
    centreId,
    person,
    onActed,
  );
  return (
    <>
      {canMatch && (
        <button
          type="button"
          className="btn btn-ghost"
          disabled={pending}
          onClick={moveToReview}
        >
          Not a contractor: move to review
        </button>
      )}
      <DeleteDialog
        centreId={centreId}
        rows={person.rows}
        personName={typedName(person)}
        label="Delete: contractor"
        initialReason="CONTRACTOR"
        onDone={onActed}
      />
      {problem && (
        <InlineFeedback
          className="import-person__problem"
          variant="error"
          title="The check-ins were not moved to review"
          description={problem}
        />
      )}
    </>
  );
}

function OtherActions({
  centreId,
  person,
  canMatch,
  canViewProfile,
  contractor,
  onSkip,
  onActed,
  onFound,
}: {
  centreId: string;
  person: PersonGroup;
  canMatch: boolean;
  canViewProfile: boolean;
  contractor: boolean;
  onSkip: () => void;
  onActed: (result: ActionResult) => void;
  onFound: (sevadar: Candidate) => void;
}) {
  const [finding, setFinding] = React.useState(false);
  return (
    <>
      <div className="import-person__other">
        {canMatch && (
          <button
            type="button"
            className="btn btn-ghost"
            aria-expanded={finding}
            onClick={() => setFinding((open) => !open)}
          >
            Find someone else
          </button>
        )}
        <button type="button" className="btn btn-ghost" onClick={onSkip}>
          Skip for now
        </button>
        <DeleteDialog
          centreId={centreId}
          rows={person.rows}
          personName={typedName(person)}
          onDone={onActed}
        />
        {contractor && (
          <ContractorActions
            centreId={centreId}
            person={person}
            canMatch={canMatch}
            onActed={onActed}
          />
        )}
      </div>
      {finding && (
        <FindSevadar
          centreId={centreId}
          profiles={canViewProfile}
          onClose={() => setFinding(false)}
          onChoose={(sevadar) => {
            onFound(sevadar);
            setFinding(false);
          }}
        />
      )}
    </>
  );
}

export function PersonCard({
  centreId,
  person,
  position,
  total,
  contractor = false,
  onSkip,
  onActed,
  headingRef,
}: Props) {
  const { canInCentre } = useCurrentUser();
  const canMatch = canInCentre("attendance_import.match", centreId);
  // The profile page reads the sevadar with this permission.
  const canViewProfile = canInCentre("sevadar.read", centreId);
  const headingId = React.useId();
  const { choices, hidden, chosen, chosenId, setChosenId, showAll, pickFound } =
    useChoiceState(person);
  const { submit, problem, pending } = useMatchSubmit(
    centreId,
    person,
    chosen,
    onActed,
  );
  useChoiceKeys(canMatch, choices, setChosenId, submit);

  return (
    <section className="import-person" aria-labelledby={headingId}>
      <CardHead
        id={headingId}
        headingRef={headingRef}
        position={position}
        total={total}
      />
      <div className="import-person__body">
        <div className="import-person__facts">
          <TypedValues person={person} />
          <CheckInSummary centreId={centreId} person={person} />
        </div>
        <div className="import-person__decide">
          <form
            onSubmit={(event) => {
              event.preventDefault();
              submit();
            }}
          >
            <Suggestions
              name={`import-choice-${person.person_key}`}
              choices={choices}
              chosenId={chosenId}
              interactive={canMatch}
              profiles={canViewProfile}
              hidden={hidden}
              onChoose={setChosenId}
              onShowMore={showAll}
            />
            {canMatch && (
              <MatchButton
                count={person.row_count}
                chosen={chosen}
                pending={pending}
                problem={problem}
              />
            )}
          </form>
          <OtherActions
            centreId={centreId}
            person={person}
            canMatch={canMatch}
            canViewProfile={canViewProfile}
            contractor={contractor}
            onSkip={onSkip}
            onActed={onActed}
            onFound={pickFound}
          />
        </div>
      </div>
    </section>
  );
}

function CardHead({
  id,
  headingRef,
  position,
  total,
}: {
  id: string;
  headingRef?: React.Ref<HTMLHeadingElement>;
  position?: number;
  total?: number;
}) {
  return (
    <header className="import-person__head">
      <h2 id={id} ref={headingRef} tabIndex={-1}>
        Who is this?
      </h2>
      {position !== undefined && total !== undefined && (
        <p className="import-person__counter">
          {personCounterText(position, total)}
        </p>
      )}
    </header>
  );
}

function MatchButton({
  count,
  chosen,
  pending,
  problem,
}: {
  count: number;
  chosen: Candidate | null;
  pending: boolean;
  problem: string | null;
}) {
  return (
    <div className="import-person__primary">
      <button
        type="submit"
        className="btn btn-primary import-match-button"
        disabled={!chosen || pending}
      >
        {pending
          ? "Matching…"
          : matchButtonText(count, chosen?.display_name ?? null)}
      </button>
      {chosen && chosen.status !== "Active" && (
        <p className="import-person__notice">
          <TriangleAlert aria-hidden="true" />
          {nonActiveText(chosen.display_name, chosen.status)}
        </p>
      )}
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
