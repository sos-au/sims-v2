"use client";

import * as React from "react";
import {
  type IntakeRecord,
  useImportRecords,
} from "@/lib/attendance-intake-api";
import { formatDisplayDate, formatDisplayTime } from "@/lib/utils";
import {
  NOT_SUPPLIED,
  alreadyInSimsText,
  stateLabel,
  warningText,
} from "./import-copy";

// The server caps one person's rows at the same number.
const MAX_ROWS = 1000;

type Cell = (record: IntakeRecord) => React.ReactNode;

type Props = {
  id: string;
  centreId: string;
  personKey: string;
  /** Only these check-ins (the people table's filtered rows); all when absent. */
  rowIds?: ReadonlySet<string>;
  /** A tick box before each check-in. */
  select?: Cell;
  /** One action after each check-in. */
  action?: Cell;
  /** What to press again after a failed load. */
  retryHint?: string;
};

function byCheckIn(a: IntakeRecord, b: IntakeRecord): number {
  return (a.event_time ?? "￿").localeCompare(b.event_time ?? "￿");
}

function statusText(record: IntakeRecord): string {
  const name = record.matched_sevadar?.display_name;
  if (record.state === "ALREADY_RECORDED" && name) {
    return alreadyInSimsText(name, record.event_time);
  }
  return stateLabel(record);
}

function CheckInRow({
  record,
  select,
  action,
}: {
  record: IntakeRecord;
  select?: Cell;
  action?: Cell;
}) {
  return (
    <tr>
      {select && <td className="import-checkins__select">{select(record)}</td>}
      <td className="import-checkins__when">
        {formatDisplayDate(record.event_time) ?? NOT_SUPPLIED}
      </td>
      <td className="import-checkins__when">
        {formatDisplayTime(record.event_time) ?? NOT_SUPPLIED}
      </td>
      <td className="import-checkins__when">
        {formatDisplayTime(record.event_end_time) ?? NOT_SUPPLIED}
      </td>
      <td>
        <span>{statusText(record)}</span>
        {record.validation_warnings.length > 0 && (
          <ul className="import-checkins__warnings">
            {record.validation_warnings.map((code) => (
              <li key={code}>{warningText(code, record)}</li>
            ))}
          </ul>
        )}
      </td>
      {action && <td className="import-checkins__action">{action(record)}</td>}
    </tr>
  );
}

function CheckInHead({ select, action }: { select: boolean; action: boolean }) {
  return (
    <thead>
      <tr>
        {select && (
          <th scope="col">
            <span className="sr-only">Select</span>
          </th>
        )}
        <th scope="col">Date</th>
        <th scope="col">Check-in</th>
        <th scope="col">Check-out</th>
        <th scope="col">Status</th>
        {action && (
          <th scope="col">
            <span className="sr-only">Action</span>
          </th>
        )}
      </tr>
    </thead>
  );
}

/** Every check-in of one person (or the given ones), in date order. */
function usePersonRecords(
  centreId: string,
  personKey: string,
  rowIds?: ReadonlySet<string>,
) {
  const filters = React.useMemo(() => ({ person_key: personKey }), [personKey]);
  const records = useImportRecords(centreId, filters);
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = records;
  const loaded = records.data.length;

  // Load the whole person so the list reads in date order.
  React.useEffect(() => {
    if (hasNextPage && !isFetchingNextPage && loaded < MAX_ROWS) {
      void fetchNextPage();
    }
  }, [hasNextPage, isFetchingNextPage, loaded, fetchNextPage]);

  const rows = React.useMemo(
    () =>
      records.data
        .filter((record) => !rowIds || rowIds.has(record.id))
        .sort(byCheckIn),
    [records.data, rowIds],
  );
  const loading = records.isLoading || (hasNextPage && loaded < MAX_ROWS);
  return { rows, loading, failed: records.isError };
}

export function PersonCheckIns({
  id,
  centreId,
  personKey,
  rowIds,
  select,
  action,
  retryHint = "press See all again",
}: Props) {
  const { rows, loading, failed } = usePersonRecords(
    centreId,
    personKey,
    rowIds,
  );

  if (failed) {
    return (
      <p id={id} className="import-checkins__message">
        The check-ins could not be loaded. Check the connection, then{" "}
        {retryHint}.
      </p>
    );
  }
  if (loading) {
    return (
      <p id={id} className="import-checkins__message" role="status">
        Loading check-ins…
      </p>
    );
  }
  return (
    <div id={id} className="import-checkins">
      <table>
        <CheckInHead select={!!select} action={!!action} />
        <tbody>
          {rows.map((record) => (
            <CheckInRow
              key={record.id}
              record={record}
              select={select}
              action={action}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}
