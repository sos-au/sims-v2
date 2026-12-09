"use client";

import { RecordsTable as SimsRecordsTable } from "@/components/ui/material-controls";
import * as React from "react";
import {
  type IntakeRecord,
  useImportRecords,
} from "@/lib/attendance-intake-api";
import { formatDisplayDate, formatDisplayTime } from "@/lib/utils";
import {
  DIFFERENT_TEXT,
  NOT_SUPPLIED,
  alreadyInSimsText,
  correctedText,
  stateLabel,
  warningText,
} from "./import-copy";
import { MissingContact } from "./reason-words";

// The server caps one person's rows at the same number.
const MAX_ROWS = 1000;

type Cell = (record: IntakeRecord) => React.ReactNode;

const HEADS = {
  date: "Date",
  in: "Check-in",
  out: "Check-out",
  status: "Status",
} as const;

type Props = {
  id: string;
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

/** Names the value for a screen reader where phones hide the header row. */
export function CellLabel({ text }: { text: string }) {
  return (
    <>
      <span className="import-checkins__label">{text}</span>{" "}
    </>
  );
}

type TypedField = {
  label: string;
  value: (record: IntakeRecord) => string | null | undefined;
  corrected?: (record: IntakeRecord) => string | null | undefined;
  mobile?: boolean;
  /** A mobile or email: a missing one is marked, not greyed. */
  contact?: boolean;
  /** An old system ID is unique to its row, so it never counts as a difference. */
  compared?: boolean;
};

const TYPED_FIELDS: readonly TypedField[] = [
  {
    label: "First name",
    value: (r) => r.raw_first_name,
    corrected: (r) => r.corrected_first_name,
  },
  {
    label: "Last name",
    value: (r) => r.raw_last_name,
    corrected: (r) => r.corrected_last_name,
  },
  {
    label: "Mobile",
    value: (r) => r.raw_mobile,
    corrected: (r) => r.corrected_mobile,
    mobile: true,
    contact: true,
  },
  {
    label: "Email",
    value: (r) => r.raw_email,
    corrected: (r) => r.corrected_email,
    contact: true,
  },
  { label: "Visitor status", value: (r) => r.raw_visitor_status },
  { label: "Company name", value: (r) => r.raw_company_name },
  {
    label: "Old system ID",
    value: (r) =>
      r.validation_warnings.includes("missing_source_id")
        ? null
        : r.source_row_reference,
    compared: false,
  },
];

function comparable(field: TypedField, record: IntakeRecord): string {
  const text = (field.value(record) ?? "").trim();
  const plain = text.replace(/\s+/g, " ").toLowerCase();
  if (!field.mobile) return plain;
  // Last nine digits, as the backend keys a person. "n/a" has no digits; it must still differ from an empty mobile.
  return text.replace(/\D/g, "").slice(-9) || plain;
}

/** The value most check-ins share, or null when none leads alone or there is one check-in. */
function commonValue(field: TypedField, rows: IntakeRecord[]): string | null {
  if (rows.length < 2 || field.compared === false) return null;
  const counts = new Map<string, number>();
  for (const record of rows) {
    const value = comparable(field, record);
    counts.set(value, (counts.get(value) ?? 0) + 1);
  }
  const ranked = [...counts.entries()].sort((a, b) => b[1] - a[1]);
  if (ranked.length > 1 && ranked[0][1] === ranked[1][1]) return null;
  return ranked[0][0];
}

function TypedValue({
  field,
  record,
  common,
}: {
  field: TypedField;
  record: IntakeRecord;
  common: string | null;
}) {
  const shown = (field.value(record) ?? "").trim();
  const text =
    shown ||
    (field.contact ? <MissingContact text={NOT_SUPPLIED} /> : NOT_SUPPLIED);
  const corrected = field.corrected?.(record);
  const differs = common !== null && comparable(field, record) !== common;
  return (
    <div className="import-checkins__typed-field">
      <dt>{field.label}</dt>{" "}
      <dd>
        {differs ? (
          <>
            <strong>{text}</strong>
            <span className="sr-only"> {DIFFERENT_TEXT}</span>
          </>
        ) : (
          <span data-empty={shown ? undefined : true}>{text}</span>
        )}
        {corrected && " "}
        {corrected && (
          <span className="import-typed__corrected">
            {correctedText(corrected)}
          </span>
        )}
      </dd>
    </div>
  );
}

function TypedRow({
  record,
  commons,
  span,
}: {
  record: IntakeRecord;
  commons: Array<string | null>;
  span: number;
}) {
  return (
    <tr className="import-checkins__typed-row">
      <td className="import-checkins__typed" colSpan={span}>
        <dl>
          {TYPED_FIELDS.map((field, n) => (
            <TypedValue
              key={field.label}
              field={field}
              record={record}
              common={commons[n]}
            />
          ))}
        </dl>
      </td>
    </tr>
  );
}

function CheckInRow({
  record,
  commons,
  select,
  action,
}: {
  record: IntakeRecord;
  commons: Array<string | null>;
  select?: Cell;
  action?: Cell;
}) {
  const span = 4 + (select ? 1 : 0) + (action ? 1 : 0);
  return (
    <>
      <tr className="import-checkins__main">
        {select && (
          <td className="import-checkins__select">{select(record)}</td>
        )}
        <td className="import-checkins__when import-checkins__date">
          <CellLabel text={HEADS.date} />
          {formatDisplayDate(record.event_time) ?? NOT_SUPPLIED}
        </td>
        <td className="import-checkins__when import-checkins__in">
          <CellLabel text={HEADS.in} />
          {formatDisplayTime(record.event_time) ?? NOT_SUPPLIED}
        </td>
        <td className="import-checkins__when import-checkins__out">
          <CellLabel text={HEADS.out} />
          {formatDisplayTime(record.event_end_time) ?? NOT_SUPPLIED}
        </td>
        <td className="import-checkins__status">
          <CellLabel text={HEADS.status} />
          <span>{statusText(record)}</span>
          {record.validation_warnings.length > 0 && (
            <ul className="import-checkins__warnings">
              {record.validation_warnings.map((code) => (
                <li key={code}>{warningText(code, record)}</li>
              ))}
            </ul>
          )}
        </td>
        {action && (
          <td className="import-checkins__action">{action(record)}</td>
        )}
      </tr>
      <TypedRow record={record} commons={commons} span={span} />
    </>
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
        <th scope="col">{HEADS.date}</th>
        <th scope="col">{HEADS.in}</th>
        <th scope="col">{HEADS.out}</th>
        <th scope="col">{HEADS.status}</th>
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
function usePersonRecords(personKey: string, rowIds?: ReadonlySet<string>) {
  const filters = React.useMemo(() => ({ person_key: personKey }), [personKey]);
  const records = useImportRecords(filters);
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
  personKey,
  rowIds,
  select,
  action,
  retryHint = "press See all again",
}: Props) {
  const { rows, loading, failed } = usePersonRecords(personKey, rowIds);
  const commons = React.useMemo(
    () => TYPED_FIELDS.map((field) => commonValue(field, rows)),
    [rows],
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
    <div id={id} className="import-checkins import-checkins--stack">
      <SimsRecordsTable>
        <CheckInHead select={!!select} action={!!action} />
        <tbody>
          {rows.map((record) => (
            <CheckInRow
              key={record.id}
              record={record}
              commons={commons}
              select={select}
              action={action}
            />
          ))}
        </tbody>
      </SimsRecordsTable>
    </div>
  );
}
