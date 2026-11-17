"use client";

import * as React from "react";
import { useCentre } from "@/components/centre-context";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { AcceptClearReview } from "@/components/attendance-import/accept-clear-review";
import {
  type CountFilter,
  CountsStrip,
} from "@/components/attendance-import/counts-strip";
import {
  CONTRACTOR_VIEW_TEXT,
  EMPTY_QUEUE_TEXT,
  NO_ACCESS_TEXT,
  type PersonGroup,
  newMatchesText,
  skippedText,
} from "@/components/attendance-import/import-copy";
import {
  type ImportNotice,
  LastActionBar,
} from "@/components/attendance-import/last-action-bar";
import {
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

export default function AttendanceImportPage() {
  const { centreId, centre } = useCentre();
  const { canInCentre, isLoading } = useCurrentUser();
  if (isLoading) return <div className="page fade-in empty">Loading…</div>;
  if (!canInCentre("attendance_import.read", centreId)) {
    return (
      <div className="page fade-in field-sheet attendance-import-page">
        <p role="alert" className="import-message">
          {NO_ACCESS_TEXT}
        </p>
      </div>
    );
  }
  return <ImportScreen centreId={centreId} centreName={centre?.name ?? null} />;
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
        <div className="attendance-title-meta">
          <span>Centre</span>
          <strong>{centreName ?? "No centre selected"}</strong>
        </div>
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
  // A count opens a fresh table: new filters, first page, nothing ticked.
  const [tableKey, setTableKey] = React.useState(0);
  const [opened, setOpened] = React.useState<string | null>(null);
  const [moved, setMoved] = React.useState(false);
  const go = (mode: Mode, person: string | null = null) => {
    setChosen(mode);
    setOpened(person);
    setMoved(true);
  };
  return {
    mode: operator ? chosen : ("table" as Mode),
    filters,
    setFilters,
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
  };
}

type MainView = ReturnType<typeof useMainView>;

function ImportScreen({
  centreId,
  centreName,
}: {
  centreId: string | null;
  centreName: string | null;
}) {
  const { canInCentre } = useCurrentUser();
  const operator =
    canInCentre("attendance_import.match", centreId) ||
    canInCentre("attendance_import.delete", centreId);
  const summary = useImportSummary(centreId);
  const { notice, setNotice, showResult } = useImportNotice();
  const view = useMainView(operator);

  return (
    <div className="page fade-in field-sheet attendance-import-page">
      <TitleBar centreName={centreName}>
        {centreId && (
          <UploadDialog
            centreId={centreId}
            onUploaded={(text) => setNotice({ text, actionId: null })}
          />
        )}
      </TitleBar>
      {centreId ? (
        <>
          <CountsStrip
            summary={summary.data}
            onOpenTable={view.openTable}
            onShowContractors={
              operator ? () => view.go("contractor") : undefined
            }
          />
          <LastActionBar
            centreId={centreId}
            notice={notice}
            onUndone={showResult}
          />
          {operator && (
            <SecondaryControls
              centreId={centreId}
              view={view}
              bulkPeople={summary.data?.bulk_people ?? 0}
              onActed={showResult}
              onChecked={(people) =>
                setNotice({ text: newMatchesText(people), actionId: null })
              }
            />
          )}
          <MainArea centreId={centreId} view={view} onActed={showResult} />
        </>
      ) : (
        <p className="import-message">
          Choose one centre in the centre switcher at the top to review its
          imported check-ins.
        </p>
      )}
    </div>
  );
}

function MainArea({
  centreId,
  view,
  onActed,
}: {
  centreId: string;
  view: MainView;
  onActed: (result: ActionResult) => void;
}) {
  if (view.mode === "table") {
    return (
      <PeopleTable
        key={view.tableKey}
        centreId={centreId}
        filters={view.filters}
        onFiltersChange={view.setFilters}
        onActed={onActed}
        onOpen={(personKey) => view.go("guided", personKey)}
        autoFocus={view.moved}
      />
    );
  }
  const contractor = view.mode === "contractor";
  return (
    <>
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
        key={view.mode}
        centreId={centreId}
        view={contractor ? "contractor" : "review"}
        openedKey={view.opened}
        onOpenedDone={view.closeOpened}
        autoFocus={view.moved}
        onActed={onActed}
      />
    </>
  );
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
  centreId: string;
  view: ImportPeopleView;
  /** A person opened from the list view goes first, outside the queue order. */
  openedKey: string | null;
  onOpenedDone: () => void;
  autoFocus: boolean;
  onActed: (result: ActionResult) => void;
};

/** The person opened from the list view; null once they have left the queue. */
function useOpenedPerson(
  centreId: string,
  openedKey: string | null,
  onOpenedDone: () => void,
) {
  const opened = useImportPerson(centreId, openedKey);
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
function useQueue(centreId: string, view: ImportPeopleView) {
  const [skipped, setSkipped] = React.useState<string[]>([]);
  const [decided, setDecided] = React.useState(0);
  // Skipped people sit at the front of the server order.
  const deepOffset =
    Math.floor(skipped.length / IMPORT_PEOPLE_PAGE_SIZE) *
    IMPORT_PEOPLE_PAGE_SIZE;
  const first = useImportPeople(centreId, view, 0);
  const deep = useImportPeople(centreId, view, deepOffset);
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
  centreId,
  view,
  person,
  queue,
  fromList,
  heading,
  onOpenedDone,
  onActed,
}: Pick<GuidedProps, "centreId" | "view" | "onOpenedDone" | "onActed"> & {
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
      centreId={centreId}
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
  const { centreId, view, openedKey, onOpenedDone, autoFocus } = props;
  const heading = React.useRef<HTMLHeadingElement>(null);
  const empty = React.useRef<HTMLParagraphElement>(null);
  const queue = useQueue(centreId, view);
  const opened = useOpenedPerson(centreId, openedKey, onOpenedDone);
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
        {EMPTY_QUEUE_TEXT}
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
  centreId,
  view,
  bulkPeople,
  onActed,
  onChecked,
}: {
  centreId: string;
  view: MainView;
  bulkPeople: number;
  onActed: (result: ActionResult) => void;
  onChecked: (people: number) => void;
}) {
  const listed = view.mode === "table";
  return (
    <div className="import-secondary">
      <button
        type="button"
        className="btn btn-ghost"
        onClick={() => view.go(listed ? "guided" : "table")}
      >
        {listed ? "Guided view" : "List view"}
      </button>
      <AcceptClearReview
        centreId={centreId}
        bulkPeople={bulkPeople}
        onActed={onActed}
      />
      <CheckForMatches centreId={centreId} onChecked={onChecked} />
      <RecentActions centreId={centreId} onUndone={onActed} />
    </div>
  );
}

function CheckForMatches({
  centreId,
  onChecked,
}: {
  centreId: string;
  onChecked: (people: number) => void;
}) {
  const { canInCentre } = useCurrentUser();
  const run = useRunMatching();
  const [problem, setProblem] = React.useState<string | null>(null);
  if (!canInCentre("attendance_import.match", centreId)) return null;

  function check() {
    setProblem(null);
    run.mutate(
      { centre_id: centreId },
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
      <button
        type="button"
        className="btn btn-ghost"
        disabled={run.isPending}
        onClick={check}
      >
        {run.isPending ? "Checking for new matches…" : "Check for new matches"}
      </button>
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
