"use client";

/**
 * Approver view: entries waiting for a decision. Approve and reject act on one
 * row; "Approve selected" sends up to 50 at once and lists every result.
 */
import * as React from "react";
import { formatDisplayDate, formatDisplayTime } from "@/lib/utils";
import { feedback } from "@/lib/feedback";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import type {
  AttendanceReviewBulkResult,
  AttendanceReviewEntryRead,
} from "@/lib/api-types";
import {
  REVIEW_PAGE_SIZE,
  reviewErrorMessage,
  useBulkApproveReviewEntries,
  useDecideReviewEntry,
  useReviewEntries,
} from "@/lib/attendance-review-api";
import {
  EmptyNote,
  Pager,
  SevadarCell,
  WhenCell,
  WhyQueued,
} from "./review-entry-parts";

type Entry = AttendanceReviewEntryRead;
const MAX_SELECTED = 50;
const MIN_NOTE = 5;
const MAX_NOTE = 500;

function nameOf(entry: Entry | undefined) {
  return entry?.sevadar_name ?? "Unnamed sevadar";
}

function RejectForm({
  onConfirm,
  onCancel,
  pending,
}: {
  onConfirm: (note: string) => void;
  onCancel: () => void;
  pending: boolean;
}) {
  const [note, setNote] = React.useState("");
  const id = React.useId();
  const trimmed = note.trim();
  return (
    <form
      className="grid gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (trimmed.length >= MIN_NOTE) onConfirm(trimmed);
      }}
    >
      <Label htmlFor={id}>Note for the submitter</Label>
      <Textarea
        id={id}
        value={note}
        onChange={(e) => setNote(e.target.value)}
        maxLength={MAX_NOTE}
        rows={2}
        autoFocus
        aria-describedby={`${id}-hint`}
      />
      <p id={`${id}-hint`} className="m-0 text-xs text-muted-foreground">
        Required. {MIN_NOTE} to {MAX_NOTE} characters.
      </p>
      <div className="row gap-2">
        <Button
          type="submit"
          variant="destructive"
          disabled={trimmed.length < MIN_NOTE || pending}
        >
          Confirm reject
        </Button>
        <Button type="button" variant="outline" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function BulkResults({
  results,
  names,
}: {
  results: AttendanceReviewBulkResult[];
  names: Record<string, string | null | undefined>;
}) {
  return (
    <section aria-label="Approve selected results" className="card-pad">
      <ul className="m-0 grid list-none gap-1 p-0">
        {results.map((r) => (
          <li key={r.id}>
            <strong>{names[r.id] ?? "Unnamed sevadar"}</strong>
            {": "}
            {r.ok ? "Approved" : `Not approved. ${r.message ?? ""}`}
          </li>
        ))}
      </ul>
    </section>
  );
}

type Names = Record<string, string | null | undefined>;

function useSelection(entries: Entry[]) {
  const [picked, setSelected] = React.useState<string[]>([]);
  // Ids that left the list (decided, refetched, other page) must not count.
  const selected = React.useMemo(
    () => picked.filter((id) => entries.some((e) => e.id === id)),
    [picked, entries],
  );
  return { selected, setSelected };
}

function useBulkApprove(
  entries: Entry[],
  selected: string[],
  handlers: {
    onDone: () => void;
    onFailed: (e: unknown) => void;
  },
) {
  const bulk = useBulkApproveReviewEntries();
  const [results, setResults] = React.useState<AttendanceReviewBulkResult[]>(
    [],
  );
  const [names, setNames] = React.useState<Names>({});
  const run = () => {
    const chosen = entries.filter((e) => selected.includes(e.id));
    bulk.mutate(
      chosen.map((e) => ({ id: e.id, row_version: e.row_version })),
      {
        onSuccess: (r) => {
          setNames(
            Object.fromEntries(chosen.map((e) => [e.id, e.sevadar_name])),
          );
          setResults(r);
          handlers.onDone();
        },
        onError: handlers.onFailed,
      },
    );
  };
  return { results, names, run, isPending: bulk.isPending };
}

function useWaitingActions(entries: Entry[]) {
  const approve = useDecideReviewEntry("approve");
  const reject = useDecideReviewEntry("reject");
  const [error, setError] = React.useState<string | null>(null);
  const { selected, setSelected } = useSelection(entries);
  const fail = (e: unknown) =>
    setError(
      reviewErrorMessage(
        e,
        "This entry could not be decided. Refresh the list and try again.",
      ),
    );
  const bulk = useBulkApprove(entries, selected, {
    onDone: () => {
      setError(null);
      setSelected([]);
    },
    onFailed: fail,
  });
  const done = (text: string) => ({
    onSuccess: () => {
      setError(null);
      feedback.success(text);
    },
    onError: fail,
  });
  return {
    error,
    results: bulk.results,
    names: bulk.names,
    selected,
    setSelected,
    clearSelection: () => setSelected([]),
    pending: approve.isPending || reject.isPending || bulk.isPending,
    approve: (e: Entry) =>
      approve.mutate(
        { id: e.id, row_version: e.row_version },
        done("Approved."),
      ),
    reject: (e: Entry, note: string, after: () => void) =>
      reject.mutate(
        { id: e.id, row_version: e.row_version, note },
        {
          onSuccess: () => {
            setError(null);
            feedback.success("Rejected.");
            after();
          },
          onError: fail,
        },
      ),
    bulkApprove: bulk.run,
  };
}

type Actions = ReturnType<typeof useWaitingActions>;

function SubmittedCell({ entry }: { entry: Entry }) {
  return (
    <div className="grid">
      <span>{entry.requested_by_name ?? "Unknown"}</span>
      <span className="faint">
        {formatDisplayDate(entry.requested_at)}{" "}
        {formatDisplayTime(entry.requested_at)}
      </span>
      <span className="faint">{entry.reason}</span>
    </div>
  );
}

function DecisionCell({
  entry,
  rejecting,
  actions,
  onReject,
}: {
  entry: Entry;
  rejecting: boolean;
  actions: Actions;
  onReject: (open: boolean) => void;
}) {
  const name = nameOf(entry);
  return (
    <td className="waiting-decision">
      {rejecting ? (
        <RejectForm
          pending={actions.pending}
          onCancel={() => onReject(false)}
          onConfirm={(note) =>
            actions.reject(entry, note, () => onReject(false))
          }
        />
      ) : (
        <div className="waiting-actions">
          <Button
            disabled={actions.pending}
            onClick={() => actions.approve(entry)}
            aria-label={`Approve ${name}`}
          >
            Approve
          </Button>
          <Button
            variant="outline"
            onClick={() => onReject(true)}
            aria-label={`Reject ${name}`}
          >
            Reject
          </Button>
        </div>
      )}
    </td>
  );
}

function Row({
  entry,
  checked,
  canSelect,
  rejecting,
  actions,
  onToggle,
  onReject,
}: {
  entry: Entry;
  checked: boolean;
  canSelect: boolean;
  rejecting: boolean;
  actions: Actions;
  onToggle: () => void;
  onReject: (open: boolean) => void;
}) {
  const name = nameOf(entry);
  return (
    <tr aria-label={name}>
      <td>
        <input
          type="checkbox"
          aria-label={`Select ${name}`}
          checked={checked}
          disabled={!checked && !canSelect}
          onChange={onToggle}
        />
      </td>
      <td>
        <SevadarCell entry={entry} />
      </td>
      <td>
        <WhenCell entry={entry} />
      </td>
      <td>
        <WhyQueued entry={entry} />
      </td>
      <td>
        <SubmittedCell entry={entry} />
      </td>
      <DecisionCell
        entry={entry}
        rejecting={rejecting}
        actions={actions}
        onReject={onReject}
      />
    </tr>
  );
}

function WaitingTable({
  entries,
  selected,
  actions,
  onToggle,
}: {
  entries: Entry[];
  selected: string[];
  actions: Actions;
  onToggle: (id: string) => void;
}) {
  const [rejectingId, setRejectingId] = React.useState<string | null>(null);
  return (
    <div className="overflow-x-auto">
      <table className="tbl tbl-static waiting-tbl">
        <thead>
          <tr>
            <th scope="col">
              <span className="sr-only">Select</span>
            </th>
            <th scope="col">Sevadar</th>
            <th scope="col">Date and time</th>
            <th scope="col">Why it needs approval</th>
            <th scope="col">Submitted by</th>
            <th scope="col" className="waiting-decision">
              Decision
            </th>
          </tr>
        </thead>
        <tbody>
          {entries.map((entry) => (
            <Row
              key={entry.id}
              entry={entry}
              checked={selected.includes(entry.id)}
              canSelect={selected.length < MAX_SELECTED}
              rejecting={rejectingId === entry.id}
              actions={actions}
              onToggle={() => onToggle(entry.id)}
              onReject={(open) => setRejectingId(open ? entry.id : null)}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function BulkBar({ actions }: { actions: Actions }) {
  const count = actions.selected.length;
  return (
    <div className="row gap-3">
      <Button
        disabled={count === 0 || actions.pending}
        onClick={actions.bulkApprove}
      >
        {count ? `Approve selected (${count})` : "Approve selected"}
      </Button>
      <span className="faint">Up to {MAX_SELECTED} at a time.</span>
    </div>
  );
}

export function WaitingPanel({ centreId }: { centreId: string | null }) {
  const [offset, setOffset] = React.useState(0);
  const { data, isLoading, isError } = useReviewEntries(
    "waiting",
    centreId,
    offset,
  );
  const entries = React.useMemo(() => data?.items ?? [], [data]);
  const actions = useWaitingActions(entries);
  const { selected, setSelected } = actions;
  // Deciding the last row of a page leaves it empty: step back a page.
  if (data && entries.length === 0 && offset > 0) {
    setOffset(Math.max(0, offset - REVIEW_PAGE_SIZE));
  }
  const changePage = (next: number) => {
    actions.clearSelection();
    setOffset(next);
  };
  const toggle = (id: string) =>
    setSelected(
      selected.includes(id)
        ? selected.filter((s) => s !== id)
        : [...selected, id],
    );

  if (isLoading)
    return <EmptyNote>Loading entries waiting for approval…</EmptyNote>;
  if (isError)
    return (
      <EmptyNote>
        Could not load the waiting entries. Refresh the page to try again.
      </EmptyNote>
    );
  return (
    <div className="grid gap-3">
      {actions.error && (
        <p role="alert" className="m-0 text-sm font-medium text-destructive">
          {actions.error}
        </p>
      )}
      <BulkBar actions={actions} />
      {actions.results.length > 0 && (
        <BulkResults results={actions.results} names={actions.names} />
      )}
      {entries.length === 0 ? (
        <EmptyNote>Nothing is waiting for approval.</EmptyNote>
      ) : (
        <WaitingTable
          entries={entries}
          selected={selected}
          actions={actions}
          onToggle={toggle}
        />
      )}
      <Pager offset={offset} total={data?.total ?? 0} onChange={changePage} />
    </div>
  );
}
