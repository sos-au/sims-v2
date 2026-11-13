"use client";

/** Entries the signed-in person sent for approval. Read-only. */
import * as React from "react";
import { useReviewEntries } from "@/lib/attendance-review-api";
import {
  EmptyNote,
  Pager,
  SevadarCell,
  StatusBadge,
  WhenCell,
  WhyQueued,
} from "./review-entry-parts";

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
      <div style={{ overflowX: "auto" }}>
        <table className="tbl">
          <thead>
            <tr>
              <th scope="col">Sevadar</th>
              <th scope="col">Date and time</th>
              <th scope="col">Why it needs approval</th>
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
                style={{ cursor: "default" }}
              >
                <td>
                  <SevadarCell entry={entry} />
                </td>
                <td>
                  <WhenCell entry={entry} />
                </td>
                <td>
                  <WhyQueued entry={entry} />
                </td>
                <td>{entry.reason}</td>
                <td>
                  <StatusBadge status={entry.status} />
                </td>
                <td>
                  {entry.decided_by_name ? (
                    <div className="grid">
                      <span>{entry.decided_by_name}</span>
                      {entry.decision_note && (
                        <span className="faint">{entry.decision_note}</span>
                      )}
                    </div>
                  ) : (
                    <span className="faint">Not decided yet</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pager offset={offset} total={data?.total ?? 0} onChange={setOffset} />
    </div>
  );
}
