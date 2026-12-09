"use client";

/** Entries the signed-in person sent for approval. Read-only. */
import { RecordsTable as SimsRecordsTable } from "@/components/ui/material-controls";
import * as React from "react";
import { ScrollCue } from "@/components/scroll-cue";
import type { AttendanceReviewEntryRead } from "@/lib/api-types";
import { useReviewEntries } from "@/lib/attendance-review-api";
import {
  EmptyNote,
  Pager,
  SevadarCell,
  StatusBadge,
  WhenCell,
} from "./review-entry-parts";

function DecisionCell({ entry }: { entry: AttendanceReviewEntryRead }) {
  if (!entry.decided_by_name) {
    return <span className="faint">Not decided yet</span>;
  }
  const sharedNote = entry.decision_note_shared ? entry.decision_note : null;
  const askForReason = entry.status === "REJECTED" && !sharedNote;
  return (
    <div className="grid">
      <span>{entry.decided_by_name}</span>
      {sharedNote && <span className="faint">{sharedNote}</span>}
      {askForReason && (
        <span className="faint">Ask an approver if you need the reason.</span>
      )}
    </div>
  );
}

function MineTable({ entries }: { entries: AttendanceReviewEntryRead[] }) {
  return (
    <ScrollCue>
      <SimsRecordsTable className="tbl tbl-static">
        <thead>
          <tr>
            <th scope="col">Sevadar</th>
            <th scope="col">Date and time</th>
            <th scope="col">Your reason</th>
            <th scope="col">Status</th>
            <th scope="col">Decision</th>
          </tr>
        </thead>
        <tbody>
          {entries.map((entry) => (
            <tr
              key={entry.id}
              aria-label={entry.sevadar_name ?? "Unnamed sevadar"}
            >
              <td>
                <SevadarCell entry={entry} />
              </td>
              <td>
                <WhenCell entry={entry} />
              </td>
              <td>{entry.reason}</td>
              <td>
                <StatusBadge status={entry.status} />
              </td>
              <td>
                <DecisionCell entry={entry} />
              </td>
            </tr>
          ))}
        </tbody>
      </SimsRecordsTable>
    </ScrollCue>
  );
}

export function MinePanel({ centreId }: { centreId: string | null }) {
  const [offset, setOffset] = React.useState(0);
  const { data, isLoading, isError } = useReviewEntries(
    "mine",
    centreId,
    offset,
  );
  const entries = data?.items ?? [];

  if (isLoading) return <EmptyNote>Loading your entries…</EmptyNote>;
  if (isError)
    return (
      <EmptyNote>
        Could not load your entries. Refresh the page to try again.
      </EmptyNote>
    );
  if (entries.length === 0)
    return <EmptyNote>You have not sent any entries for approval.</EmptyNote>;
  return (
    <div className="grid gap-3">
      <MineTable entries={entries} />
      <Pager offset={offset} total={data?.total ?? 0} onChange={setOffset} />
    </div>
  );
}
