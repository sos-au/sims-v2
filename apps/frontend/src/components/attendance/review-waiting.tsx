"use client";

/**
 * Approver view: entries waiting for a decision. Approve and reject act on one
 * row; "Approve selected" sends up to 50 at once and lists every result.
 */
import { RecordsTable as SimsRecordsTable } from "@/components/ui/material-controls";
import * as React from "react";
import { formatDisplayDate, formatDisplayTime } from "@/lib/utils";
import { feedback } from "@/lib/feedback";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { ScrollCue } from "@/components/scroll-cue";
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

type Decision = "approve" | "reject";
type DecisionDraft = { note: string; share: boolean };

const FORM_COPY = {
  approve: {
    label: "Comment (optional)",
    hint: "Optional. 5 to 500 characters.",
    confirm: "Confirm approve",
  },
  reject: {
    label: "Reason for rejecting",
    hint: "Required. 5 to 500 characters.",
    confirm: "Confirm reject",
  },
} as const;

function ShareBox({
  checked,
  disabled,
  hintId,
  onChange,
}: {
  checked: boolean;
  disabled: boolean;
  hintId: string;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label className="row gap-2 text-sm tap-label">
      <input
        type="checkbox"
        className="shrink-0"
        checked={checked}
        disabled={disabled}
        aria-describedby={hintId}
        onChange={(e) => onChange(e.target.checked)}
      />
      Show this comment to the person who sent it
    </label>
  );
}

function DecisionButtons({
  decision,
  disabled,
  onCancel,
}: {
  decision: Decision;
  disabled: boolean;
  onCancel: () => void;
}) {
  return (
    <div className="row gap-2">
      <Button
        type="submit"
        variant={decision === "reject" ? "destructive" : "default"}
        disabled={disabled}
      >
        {FORM_COPY[decision].confirm}
      </Button>
      <Button type="button" variant="outline" onClick={onCancel}>
        Cancel
      </Button>
    </div>
  );
}

function useDecisionDraft(decision: Decision) {
  const [note, setNote] = React.useState("");
  const [share, setShare] = React.useState(false);
  const trimmed = note.trim();
  const canShare = trimmed.length >= MIN_NOTE;
  const needsNote = decision === "reject" || trimmed.length > 0;
  // A short comment must not keep an earlier tick: it would come back unseen.
  const changeNote = (value: string) => {
    setNote(value);
    if (value.trim().length < MIN_NOTE) setShare(false);
  };
  return {
    note,
    trimmed,
    canShare,
    valid: needsNote ? canShare : true,
    share: canShare && share,
    changeNote,
    setShare,
  };
}

function DecisionForm({
  decision,
  name,
  onConfirm,
  onCancel,
  pending,
}: {
  decision: Decision;
  name: string;
  onConfirm: (draft: DecisionDraft) => void;
  onCancel: () => void;
  pending: boolean;
}) {
  const draft = useDecisionDraft(decision);
  const { trimmed, canShare, valid } = draft;
  const id = React.useId();
  const copy = FORM_COPY[decision];
  return (
    <form
      className="grid gap-2"
      aria-label={`${decision === "approve" ? "Approve" : "Reject"} ${name}`}
      onSubmit={(e) => {
        e.preventDefault();
        if (valid) onConfirm({ note: trimmed, share: draft.share });
      }}
    >
      <Label htmlFor={id}>{copy.label}</Label>
      <Textarea
        id={id}
        value={draft.note}
        onChange={(e) => draft.changeNote(e.target.value)}
        maxLength={MAX_NOTE}
        rows={2}
        autoFocus
        aria-describedby={`${id}-hint ${id}-short`}
      />
      <p id={`${id}-hint`} className="m-0 text-xs text-muted-foreground">
        {copy.hint}
      </p>
      {decision === "approve" && trimmed.length > 0 && !canShare && (
        <p id={`${id}-short`} className="m-0 text-xs text-muted-foreground">
          Write at least 5 characters, or clear the comment.
        </p>
      )}
      <ShareBox
        checked={draft.share}
        disabled={!canShare}
        hintId={`${id}-hint`}
        onChange={draft.setShare}
      />
      <DecisionButtons
        decision={decision}
        disabled={!valid || pending}
        onCancel={onCancel}
      />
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
  return {
    error,
    results: bulk.results,
    names: bulk.names,
    selected,
    setSelected,
    clearSelection: () => setSelected([]),
    pending: approve.isPending || reject.isPending || bulk.isPending,
    decide: (
      e: Entry,
      decision: Decision,
      draft: DecisionDraft,
      after: () => void,
    ) => {
      const body: Parameters<typeof approve.mutate>[0] = {
        id: e.id,
        row_version: e.row_version,
      };
      if (draft.note) {
        body.note = draft.note;
        body.share_note = draft.share;
      }
      (decision === "approve" ? approve : reject).mutate(body, {
        onSuccess: () => {
          setError(null);
          feedback.success(decision === "approve" ? "Approved." : "Rejected.");
          after();
        },
        onError: fail,
      });
    },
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

type OpenForm = { id: string; decision: Decision } | null;

function DecisionCell({
  entry,
  open,
  actions,
  onOpen,
}: {
  entry: Entry;
  open: Decision | null;
  actions: Actions;
  onOpen: (decision: Decision | null) => void;
}) {
  const name = nameOf(entry);
  return (
    <td className="waiting-decision">
      {open ? (
        <DecisionForm
          key={open}
          decision={open}
          name={name}
          pending={actions.pending}
          onCancel={() => onOpen(null)}
          onConfirm={(draft) =>
            actions.decide(entry, open, draft, () => onOpen(null))
          }
        />
      ) : (
        <div className="waiting-actions">
          <Button
            disabled={actions.pending}
            onClick={() => onOpen("approve")}
            aria-label={`Approve ${name}`}
          >
            Approve
          </Button>
          <Button
            variant="outline"
            onClick={() => onOpen("reject")}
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
  open,
  actions,
  onToggle,
  onOpen,
}: {
  entry: Entry;
  checked: boolean;
  canSelect: boolean;
  open: Decision | null;
  actions: Actions;
  onToggle: () => void;
  onOpen: (decision: Decision | null) => void;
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
        open={open}
        actions={actions}
        onOpen={onOpen}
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
  const [form, setForm] = React.useState<OpenForm>(null);
  return (
    <ScrollCue>
      <SimsRecordsTable className="tbl tbl-static waiting-tbl">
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
              open={form?.id === entry.id ? form.decision : null}
              actions={actions}
              onToggle={() => onToggle(entry.id)}
              onOpen={(decision) =>
                setForm(decision ? { id: entry.id, decision } : null)
              }
            />
          ))}
        </tbody>
      </SimsRecordsTable>
    </ScrollCue>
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
