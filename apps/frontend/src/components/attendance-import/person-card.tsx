"use client";

import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import * as React from "react";
import { ChevronDown, TriangleAlert } from "lucide-react";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { normalizeApiError } from "@/lib/api-error";
import {
  type ActionResult,
  useMatchPerson,
  useTagRecords,
} from "@/lib/attendance-intake-api";
import { useImportCan } from "@/lib/hooks/use-import-can";
import { DeleteDialog } from "./delete-dialog";
import { FindSevadar } from "./find-sevadar";
import {
  type Candidate,
  EARLIER_MATCHES_TEXT,
  type EarlierMatch,
  MATCHED_BEFORE,
  NOT_SUPPLIED,
  NO_CONTACT,
  NO_SUGGESTIONS_TEXT,
  type PersonGroup,
  checkInRangeText,
  correctedText,
  earlierMatchText,
  matchButtonText,
  nonActiveText,
  personCounterText,
  reasonsText,
  taggedText,
} from "./import-copy";
import { PersonCheckIns } from "./person-check-ins";
import { ProfileLink } from "./profile-link";
import { MissingContact, ReasonWords } from "./reason-words";
import { SevadarCentre, SevadarName } from "./sevadar-name";
import { NoPhotoNote, SevadarPhoto, usePhoto } from "./sevadar-photo";
import { SevadarStatus } from "./sevadar-status";

const SHOWN_SUGGESTIONS = 3;

/** A suggestion, or a sevadar that earlier check-ins of this person are matched to. */
type Choice = Candidate & { matchedBefore?: boolean };

type Props = {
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
  contact = false,
}: {
  label: string;
  value: string | null | undefined;
  corrected?: string;
  /** A mobile or email: a missing one is marked, not greyed. */
  contact?: boolean;
}) {
  return (
    <div className="import-typed__row">
      <dt>{label}</dt>
      <dd>
        {!value && contact ? (
          <MissingContact text={NOT_SUPPLIED} />
        ) : (
          <span data-empty={value ? undefined : true}>
            {value || NOT_SUPPLIED}
          </span>
        )}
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
        <Typed
          label="Mobile"
          value={person.mobile}
          corrected={fixed.mobile}
          contact
        />
        <Typed
          label="Email"
          value={person.email}
          corrected={fixed.email}
          contact
        />
        <Typed
          label="Visitor status"
          value={person.visitor_statuses.join(", ")}
        />
        <Typed label="Company name" value={person.company_names.join(", ")} />
      </dl>
    </section>
  );
}

function CheckInSummary({ person }: { person: PersonGroup }) {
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
      {open && <PersonCheckIns id={listId} personKey={person.person_key} />}
    </section>
  );
}

function ChoiceText({ id, choice }: { id?: string; choice: Choice }) {
  const reasons = reasonsText(choice.signals);
  if (choice.matchedBefore) reasons.unshift(MATCHED_BEFORE);
  const contact = [choice.mobile, choice.email].filter(Boolean).join(" · ");
  const photo = usePhoto(choice.photo_url);
  return (
    <span className="import-choice__who">
      <SevadarPhoto photo={photo} size="choice" />
      <span id={id} className="import-choice__body">
        <span className="import-choice__name">
          <SevadarName
            name={choice.display_name}
            reference={choice.human_ref}
          />
          <SevadarStatus status={choice.status} />
        </span>
        <SevadarCentre name={choice.centre_name} />
        <span className="import-choice__contact">
          {contact || <MissingContact text={NO_CONTACT} />}
        </span>
        <ReasonWords reasons={reasons} />
        <NoPhotoNote photo={photo} />
      </span>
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
  choice: Choice;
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
      {profiles && choice.profile_viewable && (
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

function EarlierWho({ match }: { match: EarlierMatch }) {
  const photo = usePhoto(match.photo_url);
  return (
    <span className="import-earlier__who">
      <SevadarPhoto photo={photo} size="listed" />
      <span>
        {earlierMatchText(match)}
        <SevadarCentre name={match.centre_name} />
        <NoPhotoNote photo={photo} />
      </span>
    </span>
  );
}

/** Owner, 17 Nov: who earlier check-ins of this person were matched to, where the choice is made. */
function EarlierMatches({
  matches,
  profiles,
}: {
  matches: EarlierMatch[];
  profiles: boolean;
}) {
  const textId = React.useId();
  if (matches.length === 0) return null;
  return (
    <div className="import-earlier">
      <p id={textId}>{EARLIER_MATCHES_TEXT}</p>
      <ul aria-labelledby={textId}>
        {matches.map((match) => (
          <li key={match.target_id}>
            <EarlierWho match={match} />
            {profiles && match.profile_viewable && (
              <ProfileLink id={match.target_id} name={match.display_name} />
            )}
          </li>
        ))}
      </ul>
    </div>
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
  choices: Choice[];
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

/** Earlier-matched sevadars first, each marked "Matched before", then the other suggestions. */
function allChoices(person: PersonGroup): Choice[] {
  const suggested = new Map(person.candidates.map((c) => [c.target_id, c]));
  const earlier: Choice[] = person.earlier_matches.map((match) => ({
    ...(suggested.get(match.target_id) ?? {
      target_id: match.target_id,
      human_ref: match.human_ref,
      display_name: match.display_name,
      status: match.status,
      mobile: match.mobile,
      email: match.email,
      photo_url: match.photo_url,
      centre_name: match.centre_name,
      profile_viewable: match.profile_viewable,
      signals: [],
    }),
    matchedBefore: true,
  }));
  const ids = new Set(earlier.map((choice) => choice.target_id));
  return [
    ...earlier,
    ...person.candidates.filter((c) => !ids.has(c.target_id)),
  ];
}

const CONTACT_SIGNALS = ["mobile_exact", "email_exact"];

// Owner rules (17 and 18 Nov): one earlier sevadar is chosen ahead of a clear
// suggestion; with two or more, the operator decides. Nobody is chosen when
// another suggestion shares the contact details and the earlier sevadar does not.
function firstChoice(person: PersonGroup): string | null {
  const earlier = person.earlier_matches;
  if (earlier.length > 1) return null;
  if (earlier.length === 1) {
    const id = earlier[0].target_id;
    const hasContact = (c: PersonGroup["candidates"][number]) =>
      c.signals.some((s) => CONTACT_SIGNALS.includes(s));
    const own = person.candidates.find((c) => c.target_id === id);
    const othersHaveContact = person.candidates.some(
      (c) => c.target_id !== id && hasContact(c),
    );
    return othersHaveContact && !(own && hasContact(own)) ? null : id;
  }
  return person.clear ? (person.candidates[0]?.target_id ?? null) : null;
}

/** The visible choices; a searched sevadar goes first, earlier matches next. */
function useChoiceState(person: PersonGroup) {
  const [chosenId, setChosenId] = React.useState<string | null>(() =>
    firstChoice(person),
  );
  const [found, setFound] = React.useState<Candidate | null>(null);
  const [all, setAll] = React.useState(false);
  const every = React.useMemo(() => allChoices(person), [person]);
  const { choices, hidden } = React.useMemo(() => {
    // Every earlier match stays in view, even past the usual three.
    const limit = Math.max(SHOWN_SUGGESTIONS, person.earlier_matches.length);
    const shown = all ? every : every.slice(0, limit);
    // A searched sevadar who is already offered keeps their reasons.
    const lead = found
      ? (every.find((c) => c.target_id === found.target_id) ?? found)
      : null;
    const visible = lead
      ? [lead, ...shown.filter((c) => c.target_id !== lead.target_id)]
      : shown;
    return { choices: visible, hidden: every.length - shown.length };
  }, [every, person.earlier_matches.length, found, all]);
  const chosen =
    [found, ...every].find((c) => c?.target_id === chosenId) ?? null;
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
  }, [chosen, match, onActed, person.person_key, person.rows]);
  return { submit, problem, pending: match.isPending };
}

/** Clears the likely-contractor tag on the person's check-ins. */
function useMoveToReview(
  person: PersonGroup,
  onActed: (result: ActionResult) => void,
) {
  const tag = useTagRecords();
  const [problem, setProblem] = React.useState<string | null>(null);

  function moveToReview() {
    setProblem(null);
    tag.mutate(
      {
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
  person,
  canMatch,
  onActed,
}: {
  person: PersonGroup;
  canMatch: boolean;
  onActed: (result: ActionResult) => void;
}) {
  const { moveToReview, problem, pending } = useMoveToReview(person, onActed);
  return (
    <>
      {canMatch && (
        <SimsActionButton
          type="button"
          className="btn btn-ghost"
          disabled={pending}
          onClick={moveToReview}
        >
          Not a contractor: move to review
        </SimsActionButton>
      )}
      <DeleteDialog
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
  person,
  canMatch,
  canViewProfile,
  contractor,
  hasChoices,
  onSkip,
  onActed,
  onFound,
}: {
  person: PersonGroup;
  canMatch: boolean;
  canViewProfile: boolean;
  contractor: boolean;
  /** "Someone else" only makes sense beside a suggestion. */
  hasChoices: boolean;
  onSkip: () => void;
  onActed: (result: ActionResult) => void;
  onFound: (sevadar: Candidate) => void;
}) {
  const [finding, setFinding] = React.useState(false);
  return (
    <>
      <div className="import-person__other">
        {canMatch && (
          <SimsActionButton
            type="button"
            className="btn btn-ghost"
            aria-expanded={finding}
            onClick={() => setFinding((open) => !open)}
          >
            {hasChoices ? "Find someone else" : "Find a sevadar"}
          </SimsActionButton>
        )}
        <SimsActionButton
          type="button"
          className="btn btn-ghost"
          onClick={onSkip}
        >
          Skip for now
        </SimsActionButton>
        <DeleteDialog
          rows={person.rows}
          personName={typedName(person)}
          onDone={onActed}
        />
        {contractor && (
          <ContractorActions
            person={person}
            canMatch={canMatch}
            onActed={onActed}
          />
        )}
      </div>
      {finding && (
        <FindSevadar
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

/** Earlier matches, suggestions, Match and the other actions. */
function DecideColumn({
  person,
  contractor,
  onSkip,
  onActed,
}: Pick<Props, "person" | "onSkip" | "onActed"> & { contractor: boolean }) {
  const can = useImportCan();
  const canMatch = can("attendance_import.match");
  // The profile page reads the sevadar with this permission.
  const canViewProfile = can("sevadar.read");
  const { choices, hidden, chosen, chosenId, setChosenId, showAll, pickFound } =
    useChoiceState(person);
  const { submit, problem, pending } = useMatchSubmit(person, chosen, onActed);
  useChoiceKeys(canMatch, choices, setChosenId, submit);

  return (
    <div className="import-person__decide">
      <form
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <EarlierMatches
          matches={person.earlier_matches}
          profiles={canViewProfile}
        />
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
        {canMatch && choices.length > 0 && (
          <MatchButton
            count={person.row_count}
            chosen={chosen}
            pending={pending}
            problem={problem}
          />
        )}
      </form>
      <OtherActions
        person={person}
        canMatch={canMatch}
        canViewProfile={canViewProfile}
        contractor={contractor}
        hasChoices={choices.length > 0}
        onSkip={onSkip}
        onActed={onActed}
        onFound={pickFound}
      />
    </div>
  );
}

export function PersonCard({
  person,
  position,
  total,
  contractor = false,
  onSkip,
  onActed,
  headingRef,
}: Props) {
  const headingId = React.useId();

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
          <CheckInSummary person={person} />
        </div>
        <DecideColumn
          person={person}
          contractor={contractor}
          onSkip={onSkip}
          onActed={onActed}
        />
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
      <SimsActionButton
        type="submit"
        className="btn btn-primary import-match-button"
        disabled={!chosen || pending}
      >
        {pending
          ? "Matching…"
          : matchButtonText(count, chosen?.display_name ?? null)}
      </SimsActionButton>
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
