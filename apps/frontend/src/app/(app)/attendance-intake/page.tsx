"use client";

import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import * as React from "react";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { useAcceptClearReview } from "@/components/attendance-import/accept-clear-review";
import {
  type CountFilter,
  CountsStrip,
} from "@/components/attendance-import/counts-strip";
import {
  CONTRACTOR_VIEW_TEXT,
  EMPTY_QUEUE_TEXT,
  NO_ACCESS_TEXT,
  NO_HOME_CENTRE_TEXT,
  NO_PEOPLE_IN_DATES_TEXT,
  type PersonGroup,
  newMatchesText,
  skippedText,
} from "@/components/attendance-import/import-copy";
import {
  type ImportNotice,
  LastActionBar,
} from "@/components/attendance-import/last-action-bar";
import {
  type CheckInDates,
  DateRange,
  DEFAULT_TABLE_FILTERS,
  type TableFilters,
} from "@/components/attendance-import/people-filters";
import { PeopleTable } from "@/components/attendance-import/people-table";
import { PersonCard } from "@/components/attendance-import/person-card";
import { RecentActions } from "@/components/attendance-import/recent-actions";
import { UploadDialog } from "@/components/attendance-import/upload-dialog";
import { normalizeApiError } from "@/lib/api-error";
import {
  type ActionResult,
  IMPORT_PEOPLE_PAGE_SIZE,
  type ImportPeopleView,
  useImportPeople,
  useImportPerson,
  useImportSummary,
  useRunMatching,
} from "@/lib/attendance-intake-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { useImportCan } from "@/lib/hooks/use-import-can";
import { toUtcNaiveDateTime } from "@/lib/utils";

export default function AttendanceImportPage() {
  const { user, canInCentre, isLoading } = useCurrentUser();
  if (isLoading) return <div className="page fade-in empty">Loading…</div>;
  const centreId = user?.database_centre_id ?? null;
  const refusal =
    user && centreId === null
      ? NO_HOME_CENTRE_TEXT
      : !canInCentre("attendance_import.read", centreId)
        ? NO_ACCESS_TEXT
        : null;
  if (refusal) {
    return (
      <div className="page fade-in field-sheet attendance-import-page">
        <p role="alert" className="import-message">
          {refusal}
        </p>
      </div>
    );
  }
  return <ImportScreen />;
}

function TitleBar({
  centreName,
  children,
}: {
  centreName: string | null;
  children: React.ReactNode;
}) {
  return (
    <div className="attendance-titlebar import-titlebar">
      <h1>Attendance Import</h1>
      <div className="import-titlebar__side">
        {centreName && (
          <div className="attendance-title-meta">
            <span>Centre</span>
            <strong>{centreName}</strong>
          </div>
        )}
        {children}
      </div>
    </div>
  );
}

/** What the last action bar shows beside the server action list. */
function useImportNotice() {
  const [notice, setNotice] = React.useState<ImportNotice | null>(null);

  // Skipped rows exist only in the reply, so they ride beside their action.
  const showResult = React.useCallback((result: ActionResult) => {
    const skipped = result.skipped ?? [];
    setNotice(
      skipped.length > 0
        ? {
            text: skippedText(skipped),
            actionId: result.action_id ?? null,
            tone: "warning",
          }
        : null,
    );
  }, []);

  return { notice, setNotice, showResult };
}

type Mode = "guided" | "contractor" | "table";

/**
 * The main area. Operators (match or delete) start on the guided card; every
 * other reader only ever sees the people table (spec 10.13).
 */
function useMainView(operator: boolean) {
  const [chosen, setChosen] = React.useState<Mode>("guided");
  const [filters, setFilters] = React.useState<TableFilters>(
    DEFAULT_TABLE_FILTERS,
  );
  // The guided view keeps its own dates, apart from the list view filters.
  const [dates, setDates] = React.useState<CheckInDates>({ from: "", to: "" });
  // A count opens a fresh table: new filters, first page, nothing ticked.
  const [tableKey, setTableKey] = React.useState(0);
  const [opened, setOpened] = React.useState<string | null>(null);
  const [moved, setMoved] = React.useState(false);
  const go = (mode: Mode, person: string | null = null) => {
    setChosen(mode);
    setOpened(person);
    setMoved(true);
  };
  const mode = operator ? chosen : ("table" as Mode);
  return {
    mode,
    filters,
    setFilters,
    dates,
    // New dates are not a change of view: focus stays in the date box.
    setDates: (next: CheckInDates) => {
      setDates(next);
      setMoved(false);
    },
    tableKey,
    opened,
    moved,
    closeOpened: React.useCallback(() => setOpened(null), []),
    openTable: (filter: CountFilter) => {
      setFilters({ ...DEFAULT_TABLE_FILTERS, ...filter });
      setTableKey((key) => key + 1);
      go("table");
    },
    go,
    // In the list view, "Show" and "Hide" change only the "Likely contractor"
    // filter, for every user; the guided view keeps its own settings.
    showContractors: () => {
      if (mode === "table")
        setFilters({ ...filters, likely_contractor: "only" });
      else go("contractor");
    },
    contractorsShown:
      mode === "contractor" ||
      (mode === "table" && filters.likely_contractor === "only"),
    hideContractors: () => {
      if (mode === "contractor") go("guided");
      else setFilters({ ...filters, likely_contractor: "hide" });
    },
  };
}

type MainView = ReturnType<typeof useMainView>;

function ImportScreen() {
  const can = useImportCan();
  const operator =
    can("attendance_import.match") || can("attendance_import.delete");
  const summary = useImportSummary();
  const { notice, setNotice, showResult } = useImportNotice();
  const view = useMainView(operator);

  return (
    <div className="page fade-in field-sheet attendance-import-page">
      <TitleBar centreName={summary.data?.centre_name ?? null}>
        <UploadDialog
          onUploaded={(text) => setNotice({ text, actionId: null })}
        />
      </TitleBar>
      <CountsStrip
        summary={summary.data}
        onOpenTable={view.openTable}
        onShowContractors={view.showContractors}
        contractorsShown={view.contractorsShown}
        onHideContractors={view.hideContractors}
      />
      <LastActionBar notice={notice} onUndone={showResult} />
      {operator && (
        <SecondaryControls
          view={view}
          bulkPeople={summary.data?.bulk_people ?? 0}
          onActed={showResult}
          onChecked={(people) =>
            setNotice({ text: newMatchesText(people), actionId: null })
          }
        />
      )}
      <MainArea view={view} onActed={showResult} />
    </div>
  );
}

function MainArea({
  view,
  onActed,
}: {
  view: MainView;
  onActed: (result: ActionResult) => void;
}) {
  if (view.mode === "table") {
    return (
      <PeopleTable
        key={view.tableKey}
        filters={view.filters}
        onFiltersChange={view.setFilters}
        onActed={onActed}
        onOpen={(personKey) => view.go("guided", personKey)}
        autoFocus={view.moved}
      />
    );
  }
  const contractor = view.mode === "contractor";
  const { from, to } = view.dates;
  return (
    <>
      <GuidedDates dates={view.dates} onChange={view.setDates} />
      {contractor && (
        <p className="import-view-note">
          <span>{CONTRACTOR_VIEW_TEXT}</span>
          <button
            type="button"
            className="import-link-button"
            onClick={() => view.go("guided")}
          >
            Back to review
          </button>
        </p>
      )}
      <GuidedReview
        key={`${view.mode}|${from}|${to}`}
        view={contractor ? "contractor" : "review"}
        dates={view.dates}
        openedKey={view.opened}
        onOpenedDone={view.closeOpened}
        autoFocus={view.moved}
        onActed={onActed}
      />
    </>
  );
}

function GuidedDates({
  dates,
  onChange,
}: {
  dates: CheckInDates;
  onChange: (dates: CheckInDates) => void;
}) {
  const id = React.useId();
  return (
    <form
      className="import-filters import-guided-dates"
      role="search"
      aria-label="Filter people by check-in date"
      onSubmit={(event) => event.preventDefault()}
    >
      <DateRange
        id={id}
        filters={dates}
        set={(patch) => onChange({ ...dates, ...patch })}
      />
    </form>
  );
}

/** The centre's days as the UTC bounds the server compares check-in times with. */
function datesQuery({ from, to }: CheckInDates) {
  const query: { event_from?: string; event_to?: string } = {};
  const start = from && toUtcNaiveDateTime(from, undefined, false);
  const end = to && toUtcNaiveDateTime(to, undefined, true);
  if (start) query.event_from = start;
  if (end) query.event_to = end;
  return query;
}

/**
 * When the card changes under the operator (match, skip, delete), the control
 * they used is gone and focus falls to the page; put it on the new question.
 * A card shown after a change of view takes focus at once.
 */
function useFocusOnChange(
  key: string | null,
  autoFocus: boolean,
  heading: React.RefObject<HTMLHeadingElement | null>,
  empty: React.RefObject<HTMLParagraphElement | null>,
) {
  const previous = React.useRef<string | null>(null);
  React.useEffect(() => {
    if (key === null) return;
    const first = previous.current === null;
    const changed = !first && previous.current !== key;
    previous.current = key;
    const active = document.activeElement;
    const lost = !active || active === document.body;
    if ((changed && lost) || (first && autoFocus)) {
      (heading.current ?? empty.current)?.focus();
    }
  }, [key, autoFocus, heading, empty]);
}

type Current = { person: PersonGroup; wrapped: boolean } | null;

/** The first person not skipped in this session; once all are skipped, the earliest skip. */
function pickPerson(
  pages: Array<PersonGroup[] | undefined>,
  skipped: string[],
): Current {
  for (const items of pages) {
    const next = items?.find((item) => !skipped.includes(item.person_key));
    if (next) return { person: next, wrapped: false };
  }
  const first = pages[0] ?? [];
  for (const key of skipped) {
    const again = first.find((item) => item.person_key === key);
    if (again) return { person: again, wrapped: true };
  }
  return first[0] ? { person: first[0], wrapped: true } : null;
}

type GuidedProps = {
  view: ImportPeopleView;
  /** Only people with a waiting check-in in these dates come up. */
  dates: CheckInDates;
  /** A person opened from the list view goes first, outside the queue order. */
  openedKey: string | null;
  onOpenedDone: () => void;
  autoFocus: boolean;
  onActed: (result: ActionResult) => void;
};

/** The person opened from the list view; null once they have left the queue. */
function useOpenedPerson(openedKey: string | null, onOpenedDone: () => void) {
  const opened = useImportPerson(openedKey);
  const gone = !!openedKey && opened.data === null;
  React.useEffect(() => {
    if (gone) onOpenedDone();
  }, [gone, onOpenedDone]);
  return {
    person: openedKey ? (opened.data ?? null) : null,
    loading: !!openedKey && opened.isLoading,
  };
}

/** Skip only reorders this session; matched and deleted people leave the queue on the server. */
function useQueue(view: ImportPeopleView, dates: CheckInDates) {
  const [skipped, setSkipped] = React.useState<string[]>([]);
  const [decided, setDecided] = React.useState(0);
  // Skipped people sit at the front of the server order.
  const deepOffset =
    Math.floor(skipped.length / IMPORT_PEOPLE_PAGE_SIZE) *
    IMPORT_PEOPLE_PAGE_SIZE;
  const query = datesQuery(dates);
  const first = useImportPeople(view, 0, query);
  const deep = useImportPeople(view, deepOffset, query);
  const pick = pickPerson([first.data?.items, deep.data?.items], skipped);
  const total = (first.data?.total ?? 0) + decided;
  return {
    first,
    pick,
    total,
    position: (current: NonNullable<Current>) => {
      const key = current.person.person_key;
      const passed = current.wrapped ? skipped.indexOf(key) : skipped.length;
      return Math.min(decided + Math.max(passed, 0) + 1, total);
    },
    skip: (key: string) =>
      setSkipped((keys) => [...keys.filter((k) => k !== key), key]),
    decide: (key: string) => {
      setDecided((count) => count + 1);
      setSkipped((keys) => keys.filter((k) => k !== key));
    },
  };
}

function QueueStatus({ loading }: { loading: boolean }) {
  if (loading) {
    return (
      <div
        className="import-person import-person--loading"
        role="status"
        aria-label="Loading the people to review"
      />
    );
  }
  return (
    <p className="import-message" role="alert">
      The people to review could not be loaded. Check the connection, then
      refresh the page.
    </p>
  );
}

/** The card on screen: a person opened from the list goes back to the queue order after it. */
function CurrentCard({
  view,
  person,
  queue,
  fromList,
  heading,
  onOpenedDone,
  onActed,
}: Pick<GuidedProps, "view" | "onOpenedDone" | "onActed"> & {
  person: PersonGroup;
  queue: ReturnType<typeof useQueue>;
  fromList: boolean;
  heading: React.RefObject<HTMLHeadingElement | null>;
}) {
  const done = (result: ActionResult) => {
    if (result.action_id && !result.skipped?.length) {
      if (fromList) onOpenedDone();
      else queue.decide(person.person_key);
    }
    onActed(result);
  };
  const counted = !fromList && queue.pick !== null;
  return (
    <PersonCard
      key={person.person_key}
      person={person}
      headingRef={heading}
      position={counted && queue.pick ? queue.position(queue.pick) : undefined}
      total={counted ? queue.total : undefined}
      contractor={
        view === "contractor" || person.tagged_count >= person.row_count
      }
      onSkip={() => (fromList ? onOpenedDone() : queue.skip(person.person_key))}
      onActed={done}
    />
  );
}

function GuidedReview(props: GuidedProps) {
  const { view, dates, openedKey, onOpenedDone, autoFocus } = props;
  const heading = React.useRef<HTMLHeadingElement>(null);
  const empty = React.useRef<HTMLParagraphElement>(null);
  const queue = useQueue(view, dates);
  const opened = useOpenedPerson(openedKey, onOpenedDone);
  const person = opened.person ?? queue.pick?.person ?? null;
  const loading = queue.first.isLoading || opened.loading;
  useFocusOnChange(
    !loading && !queue.first.isError ? (person?.person_key ?? "empty") : null,
    autoFocus,
    heading,
    empty,
  );

  if (loading) return <QueueStatus loading />;
  if (queue.first.isError) return <QueueStatus loading={false} />;
  if (!person) {
    return (
      <p ref={empty} tabIndex={-1} className="import-message import-empty">
        {dates.from || dates.to ? NO_PEOPLE_IN_DATES_TEXT : EMPTY_QUEUE_TEXT}
      </p>
    );
  }
  return (
    <CurrentCard
      {...props}
      key={person.person_key}
      person={person}
      queue={queue}
      fromList={opened.person !== null}
      heading={heading}
    />
  );
}

function SecondaryControls({
  view,
  bulkPeople,
  onActed,
  onChecked,
}: {
  view: MainView;
  bulkPeople: number;
  onActed: (result: ActionResult) => void;
  onChecked: (people: number) => void;
}) {
  const listed = view.mode === "table";
  const clear = useAcceptClearReview({ bulkPeople, onActed });
  return (
    <>
      <div className="import-secondary">
        <SimsActionButton
          type="button"
          className="btn btn-ghost"
          onClick={() => view.go(listed ? "guided" : "table")}
        >
          {listed ? "Guided view" : "List view"}
        </SimsActionButton>
        {clear.button}
        <CheckForMatches onChecked={onChecked} />
        <RecentActions onUndone={onActed} />
      </div>
      {clear.panel}
    </>
  );
}

function CheckForMatches({
  onChecked,
}: {
  onChecked: (people: number) => void;
}) {
  const can = useImportCan();
  const run = useRunMatching();
  const [problem, setProblem] = React.useState<string | null>(null);
  if (!can("attendance_import.match")) return null;

  function check() {
    setProblem(null);
    run.mutate(
      {},
      {
        onSuccess: (result) => onChecked(result.people_newly_suggested),
        onError: (caught) =>
          setProblem(
            normalizeApiError(caught, {
              title: "Matching was not checked",
              description:
                "The server did not answer. Check the connection, then try again.",
            }).description,
          ),
      },
    );
  }

  return (
    <>
      <SimsActionButton
        type="button"
        className="btn btn-ghost"
        disabled={run.isPending}
        onClick={check}
      >
        {run.isPending ? "Checking for new matches…" : "Check for new matches"}
      </SimsActionButton>
      {problem && (
        <InlineFeedback
          variant="error"
          title="Matching was not checked"
          description={problem}
        />
      )}
    </>
  );
}
