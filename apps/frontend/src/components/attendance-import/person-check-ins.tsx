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

type Props = { id: string; centreId: string; personKey: string };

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

function CheckInRow({ record }: { record: IntakeRecord }) {
  return (
    <tr>
      <td>{formatDisplayDate(record.event_time) ?? NOT_SUPPLIED}</td>
      <td>{formatDisplayTime(record.event_time) ?? NOT_SUPPLIED}</td>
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
    </tr>
  );
}

export function PersonCheckIns({ id, centreId, personKey }: Props) {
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
    () => [...records.data].sort(byCheckIn),
    [records.data],
  );

  if (records.isError) {
    return (
      <p id={id} className="import-checkins__message">
        The check-ins could not be loaded. Check the connection, then press See
        all again.
      </p>
    );
  }
  if (records.isLoading || (hasNextPage && loaded < MAX_ROWS)) {
    return (
      <p id={id} className="import-checkins__message" role="status">
        Loading check-ins…
      </p>
    );
  }
  return (
    <div id={id} className="import-checkins">
      <table>
        <thead>
          <tr>
            <th scope="col">Date</th>
            <th scope="col">Check-in</th>
            <th scope="col">Status</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((record) => (
            <CheckInRow key={record.id} record={record} />
          ))}
        </tbody>
      </table>
    </div>
  );
}
