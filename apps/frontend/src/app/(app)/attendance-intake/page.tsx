"use client";

import * as React from "react";
import { useCentre } from "@/components/centre-context";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { CountsStrip } from "@/components/attendance-import/counts-strip";
import {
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
  type Acted,
  PersonCard,
} from "@/components/attendance-import/person-card";
import { UploadDialog } from "@/components/attendance-import/upload-dialog";
import { normalizeApiError } from "@/lib/api-error";
import {
  type ActionResult,
  IMPORT_PEOPLE_PAGE_SIZE,
  useImportPeople,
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
  const [names, setNames] = React.useState<Record<string, string>>({});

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

  const onActed = React.useCallback(
    ({ result, target }: Acted) => {
      if (target) setNames((known) => ({ ...known, [target.id]: target.name }));
      showResult(result);
    },
    [showResult],
  );

  return { notice, setNotice, names, showResult, onActed };
}

function ImportScreen({
  centreId,
  centreName,
}: {
  centreId: string | null;
  centreName: string | null;
}) {
  const summary = useImportSummary(centreId);
  const { notice, setNotice, names, showResult, onActed } = useImportNotice();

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
          <CountsStrip summary={summary.data} />
          <LastActionBar
            centreId={centreId}
            notice={notice}
            names={names}
            onUndone={showResult}
          />
          <GuidedReview centreId={centreId} onActed={onActed} />
          <SecondaryControls
            centreId={centreId}
            onChecked={(people) =>
              setNotice({ text: newMatchesText(people), actionId: null })
            }
          />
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

/**
 * One person at a time in the server's order. Skip only reorders this
 * session; matched and deleted people leave the queue on the server.
 */
function GuidedReview({
  centreId,
  onActed,
}: {
  centreId: string;
  onActed: (acted: Acted) => void;
}) {
  const [skipped, setSkipped] = React.useState<string[]>([]);
  const [decided, setDecided] = React.useState(0);
  // Skipped people sit at the front of the server order.
  const deepOffset =
    Math.floor(skipped.length / IMPORT_PEOPLE_PAGE_SIZE) *
    IMPORT_PEOPLE_PAGE_SIZE;
  const first = useImportPeople(centreId, "review", 0);
  const deep = useImportPeople(centreId, "review", deepOffset);
  const pick = pickPerson([first.data?.items, deep.data?.items], skipped);

  if (first.isLoading) {
    return (
      <div
        className="import-person import-person--loading"
        role="status"
        aria-label="Loading the people to review"
      />
    );
  }
  if (first.isError) {
    return (
      <p className="import-message" role="alert">
        The people to review could not be loaded. Check the connection, then
        refresh the page.
      </p>
    );
  }
  if (!pick) {
    return <p className="import-message import-empty">{EMPTY_QUEUE_TEXT}</p>;
  }

  const { person, wrapped } = pick;
  const total = (first.data?.total ?? 0) + decided;
  const passed = wrapped ? skipped.indexOf(person.person_key) : skipped.length;
  return (
    <PersonCard
      key={person.person_key}
      centreId={centreId}
      person={person}
      position={Math.min(decided + Math.max(passed, 0) + 1, total)}
      total={total}
      onSkip={() =>
        setSkipped((keys) => [
          ...keys.filter((key) => key !== person.person_key),
          person.person_key,
        ])
      }
      onActed={(acted) => {
        if (acted.result.action_id && !acted.result.skipped?.length) {
          setDecided((count) => count + 1);
          setSkipped((keys) => keys.filter((key) => key !== person.person_key));
        }
        onActed(acted);
      }}
    />
  );
}

function SecondaryControls({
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
    <div className="import-secondary">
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
    </div>
  );
}
