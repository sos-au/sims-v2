"use client";

import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import * as React from "react";
import { ChevronDown } from "lucide-react";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { normalizeApiError } from "@/lib/api-error";
import {
  type ActionResult,
  type IntakeRecord,
  PEOPLE_TABLE_PAGE_SIZE,
  type PersonSummary,
  useImportPeopleTable,
  useRestoreRecords,
  useUndoRecords,
} from "@/lib/attendance-intake-api";
import { useImportCan } from "@/lib/hooks/use-import-can";
import { formatDisplayDate, formatDisplayTime } from "@/lib/utils";
import {
  NO_PEOPLE_MATCH,
  pageRangeText,
  NOT_SUPPLIED,
  checkInRangeText,
  personNameText,
  personStatusText,
} from "./import-copy";
import { PeopleFilters, type TableFilters, tableQuery } from "./people-filters";
import { PersonCheckIns } from "./person-check-ins";
import { MissingContact } from "./reason-words";
import {
  LIST_UNDO_REASON,
  type Picked,
  type PickedKind,
  SelectionBar,
  type SelectionAccess,
} from "./selection-bar";

/** Typed name, mobile and check-in range; a missing mobile is marked, not greyed. */
function PersonLineText({ person }: { person: PersonSummary }) {
  const range = checkInRangeText(
    person.row_count,
    person.first_event_time,
    person.last_event_time,
  );
  return (
    <span className="import-row__line">
      {personNameText(person)} ·{" "}
      {person.mobile || <MissingContact text={NOT_SUPPLIED} />} · {range}
    </span>
  );
}

type Props = {
  filters: TableFilters;
  onFiltersChange: (next: TableFilters) => void;
  onActed: (result: ActionResult) => void;
  /** Opens a person to review in the guided card. */
  onOpen: (personKey: string) => void;
  /** Shown after a change of view: the table takes focus. */
  autoFocus?: boolean;
};

const MATCHED = new Set(["PUBLISHED", "ALREADY_RECORDED"]);
const QUEUE = new Set(["RECEIVED", "UNMATCHED", "SUGGESTIONS_READY"]);

/** Each control by its permission; read-only users (no match, no delete) get none. */
function useTableAccess() {
  const can = useImportCan();
  const match = can("attendance_import.match");
  const remove = can("attendance_import.delete");
  const operator = match || remove;
  const selection: SelectionAccess = {
    undo: operator && match,
    bulk: operator && can("attendance_import.bulk"),
  };
  return {
    match,
    remove,
    operator,
    selection,
    selectable: selection.undo || selection.bulk,
  };
}

type Access = ReturnType<typeof useTableAccess>;

function useSelection() {
  const [picked, setPicked] = React.useState<Map<string, Picked>>(new Map());
  const toggle = React.useCallback((rows: Picked[], on: boolean) => {
    setPicked((current) => {
      const next = new Map(current);
      for (const row of rows) {
        if (on) next.set(row.record_id, row);
        else next.delete(row.record_id);
      }
      return next;
    });
  }, []);
  const clear = React.useCallback(() => setPicked(new Map()), []);
  return { picked, toggle, clear };
}

type Selection = ReturnType<typeof useSelection>;

function whenText(record: IntakeRecord): string {
  return [
    formatDisplayDate(record.event_time),
    formatDisplayTime(record.event_time),
  ]
    .filter(Boolean)
    .join(" ");
}

/** Undo and Restore on one check-in; the result goes to the last action bar. */
function useRowCommands(onDone: (r: ActionResult) => void) {
  const undo = useUndoRecords();
  const restore = useRestoreRecords();
  const [problem, setProblem] = React.useState<string | null>(null);
  const handlers = {
    onSuccess: (result: ActionResult) => {
      setProblem(null);
      onDone(result);
    },
    onError: (caught: unknown) =>
      setProblem(
        normalizeApiError(caught, {
          title: "The check-in was not changed",
          description:
            "The server did not answer. Check the connection, then try again.",
        }).description,
      ),
  };
  const rows = (record: IntakeRecord) => [
    { record_id: record.id, row_version: record.row_version },
  ];
  return {
    problem,
    busy: undo.isPending || restore.isPending,
    undo: (record: IntakeRecord) =>
      undo.mutate({ reason: LIST_UNDO_REASON, rows: rows(record) }, handlers),
    restore: (record: IntakeRecord) =>
      restore.mutate({ rows: rows(record) }, handlers),
  };
}

type RowCommands = ReturnType<typeof useRowCommands>;

function CheckInAction({
  record,
  personKey,
  access,
  commands,
  onOpen,
}: {
  record: IntakeRecord;
  personKey: string;
  access: Access;
  commands: RowCommands;
  onOpen: (personKey: string) => void;
}) {
  const when = whenText(record);
  let action: [string, () => void] | null = null;
  if (MATCHED.has(record.state) && access.match) {
    action = ["Undo", () => commands.undo(record)];
  } else if (record.state === "REJECTED" && access.remove) {
    action = ["Restore", () => commands.restore(record)];
  } else if (QUEUE.has(record.state) && access.operator) {
    action = ["Open", () => onOpen(personKey)];
  }
  if (!action) return null;
  const [label, run] = action;
  return (
    <button
      type="button"
      className="import-link-button"
      aria-label={`${label} check-in ${when}`}
      disabled={commands.busy}
      onClick={run}
    >
      {label}
    </button>
  );
}

type RowProps = {
  person: PersonSummary;
  access: Access;
  selection: Selection;
  commands: RowCommands;
  onOpen: (personKey: string) => void;
};

function kindOf(state: string): PickedKind {
  if (state === "PUBLISHED") return "matched";
  return QUEUE.has(state) ? "review" : "other";
}

/** Ticking a whole person or one check-in; a check-in's own state is known only when ticked in the list. */
function usePersonPick(person: PersonSummary, selection: Selection) {
  const base = {
    person_key: person.person_key,
    top: person.top_candidate?.target_id ?? null,
    person: {
      matched: person.matched.reduce((sum, match) => sum + match.count, 0),
      review: person.review_count + person.contractor_count,
    },
  };
  const ticked = person.rows.filter((row) =>
    selection.picked.has(row.record_id),
  ).length;
  return {
    all: ticked > 0 && ticked === person.rows.length,
    some: ticked > 0 && ticked < person.rows.length,
    person: (on: boolean) =>
      selection.toggle(
        person.rows.map((row) => ({ ...base, ...row, kind: null })),
        on,
      ),
    record: (record: IntakeRecord, on: boolean) =>
      selection.toggle(
        [
          {
            ...base,
            record_id: record.id,
            row_version: record.row_version,
            kind: kindOf(record.state),
          },
        ],
        on,
      ),
  };
}

function PersonHead({
  person,
  access,
  pick,
  open,
  listId,
  onToggle,
}: Pick<RowProps, "person" | "access"> & {
  pick: ReturnType<typeof usePersonPick>;
  open: boolean;
  listId: string;
  onToggle: () => void;
}) {
  const status = personStatusText(person);
  return (
    <div className="import-row__head">
      {access.selectable && (
        <input
          type="checkbox"
          aria-label={`Select ${personNameText(person)}'s check-ins`}
          checked={pick.all}
          ref={(box) => {
            if (box) box.indeterminate = pick.some;
          }}
          onChange={(event) => pick.person(event.target.checked)}
        />
      )}
      <button
        type="button"
        className="import-row__toggle"
        aria-expanded={open}
        aria-controls={listId}
        onClick={onToggle}
      >
        <span className="import-row__text">
          <PersonLineText person={person} />
          {status && <span className="import-row__status">{status}</span>}
        </span>
        <ChevronDown aria-hidden="true" data-open={open} />
      </button>
    </div>
  );
}

function PersonRow(props: RowProps) {
  const { person, access, selection, commands, onOpen } = props;
  const listId = React.useId();
  const [open, setOpen] = React.useState(false);
  const pick = usePersonPick(person, selection);
  const rowIds = React.useMemo(
    () => new Set(person.rows.map((row) => row.record_id)),
    [person.rows],
  );
  const select = (record: IntakeRecord) => (
    <input
      type="checkbox"
      aria-label={`Select check-in ${whenText(record)}`}
      checked={selection.picked.has(record.id)}
      onChange={(event) => pick.record(record, event.target.checked)}
    />
  );
  const action = (record: IntakeRecord) => (
    <CheckInAction
      record={record}
      personKey={person.person_key}
      access={access}
      commands={commands}
      onOpen={onOpen}
    />
  );
  return (
    <li className="import-row" data-open={open}>
      <PersonHead
        person={person}
        access={access}
        pick={pick}
        open={open}
        listId={listId}
        onToggle={() => setOpen((shown) => !shown)}
      />
      {open && (
        <PersonCheckIns
          id={listId}
          personKey={person.person_key}
          rowIds={rowIds}
          retryHint="open the person again"
          select={access.selectable ? select : undefined}
          action={access.operator ? action : undefined}
        />
      )}
    </li>
  );
}

function Pager({
  page,
  total,
  onPage,
}: {
  page: number;
  total: number;
  onPage: (page: number) => void;
}) {
  if (total <= PEOPLE_TABLE_PAGE_SIZE) return null;
  const first = page * PEOPLE_TABLE_PAGE_SIZE + 1;
  const last = Math.min(total, first + PEOPLE_TABLE_PAGE_SIZE - 1);
  return (
    <nav className="import-pager" aria-label="Pages of people">
      <SimsActionButton
        type="button"
        className="btn btn-ghost"
        disabled={page === 0}
        onClick={() => onPage(page - 1)}
      >
        Previous
      </SimsActionButton>
      <p>{pageRangeText(first, last, total)}</p>
      <SimsActionButton
        type="button"
        className="btn btn-ghost"
        disabled={last >= total}
        onClick={() => onPage(page + 1)}
      >
        Next
      </SimsActionButton>
    </nav>
  );
}

function TableBody({
  query,
  page,
  onPage,
  rowProps,
}: {
  query: ReturnType<typeof tableQuery>;
  page: number;
  onPage: (page: number) => void;
  rowProps: Omit<React.ComponentProps<typeof PersonRow>, "person">;
}) {
  const table = useImportPeopleTable(query, page);
  if (table.isLoading) {
    return (
      <p className="import-message" role="status">
        Loading people…
      </p>
    );
  }
  if (table.isError || !table.data) {
    return (
      <p className="import-message" role="alert">
        The people could not be loaded. Check the connection, then refresh the
        page.
      </p>
    );
  }
  const { items, total } = table.data;
  if (items.length === 0) {
    return <p className="import-message import-empty">{NO_PEOPLE_MATCH}</p>;
  }
  return (
    <>
      <ul className="import-rows">
        {items.map((person) => (
          <PersonRow key={person.person_key} person={person} {...rowProps} />
        ))}
      </ul>
      <Pager page={page} total={total} onPage={onPage} />
    </>
  );
}

/**
 * Page and selection follow the filters: a new filter starts again at the
 * first page with nothing ticked, and every action clears the selection.
 */
function useTableState(filters: TableFilters, onActed: Props["onActed"]) {
  const selection = useSelection();
  const [page, setPage] = React.useState(0);
  const query = React.useMemo(() => tableQuery(filters), [filters]);
  const queryKey = JSON.stringify(query);
  const [seenKey, setSeenKey] = React.useState(queryKey);
  if (seenKey !== queryKey) {
    setSeenKey(queryKey);
    setPage(0);
    selection.clear();
  }
  const { clear } = selection;
  const done = React.useCallback(
    (result: ActionResult) => {
      clear();
      onActed(result);
    },
    [clear, onActed],
  );
  return { selection, page, setPage, query, done };
}

/** Focus moves to the table when it first appears after a change of view, never later. */
function useFocusOnMount(autoFocus: boolean) {
  const section = React.useRef<HTMLElement>(null);
  const focusOnMount = React.useRef(autoFocus);
  React.useEffect(() => {
    if (focusOnMount.current) section.current?.focus();
  }, []);
  return section;
}

/** One row for each typed person (spec 10.7); operators also tick and act. */
export function PeopleTable({
  filters,
  onFiltersChange,
  onActed,
  onOpen,
  autoFocus = false,
}: Props) {
  const section = useFocusOnMount(autoFocus);
  const access = useTableAccess();
  const { selection, page, setPage, query, done } = useTableState(
    filters,
    onActed,
  );
  const commands = useRowCommands(done);
  const picked = [...selection.picked.values()];

  return (
    <section
      ref={section}
      tabIndex={-1}
      className="import-table"
      aria-label="People"
    >
      <PeopleFilters filters={filters} onChange={onFiltersChange} />
      {access.selectable && picked.length > 0 && (
        <SelectionBar picked={picked} access={access.selection} onDone={done} />
      )}
      {commands.problem && (
        <InlineFeedback
          variant="error"
          title="The check-in was not changed"
          description={commands.problem}
        />
      )}
      <TableBody
        query={query}
        page={page}
        onPage={setPage}
        rowProps={{ access, selection, commands, onOpen }}
      />
    </section>
  );
}
