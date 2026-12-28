"use client";

import * as React from "react";
import {
  type ImportPeopleTableFilters,
  useImportBatches,
} from "@/lib/attendance-intake-api";
import { toUtcNaiveDateTime } from "@/lib/utils";
import { fileOptionText } from "./import-copy";

export type TableStatus = NonNullable<ImportPeopleTableFilters["status"]>;
export type ContractorMode = NonNullable<
  ImportPeopleTableFilters["likely_contractor"]
>;
export type TableSort = NonNullable<ImportPeopleTableFilters["sort"]>;

/** What the operator chose on screen; `tableQuery` turns it into the API query. */
export type TableFilters = {
  search: string;
  status: TableStatus | null;
  likely_contractor: ContractorMode;
  batch_id: string | null;
  visitor_status: string;
  from: string;
  to: string;
  sort: TableSort;
};

export const DEFAULT_TABLE_FILTERS: TableFilters = {
  search: "",
  status: null,
  likely_contractor: "hide",
  batch_id: null,
  visitor_status: "",
  from: "",
  to: "",
  sort: "most",
};

const STATUS_OPTIONS: ReadonlyArray<[TableStatus | "", string]> = [
  ["", "Every status"],
  ["review", "To review"],
  ["matched", "Matched"],
  ["already", "Already in SIMS"],
  ["deleted", "Deleted"],
  ["invalid", "Can't be read"],
];

const CONTRACTOR_OPTIONS: ReadonlyArray<[ContractorMode, string]> = [
  ["hide", "Hide"],
  ["only", "Show only"],
  ["all", "Show all"],
];

const SORT_OPTIONS: ReadonlyArray<[TableSort, string]> = [
  ["most", "Most check-ins first"],
  ["fewest", "Fewest check-ins first"],
  ["recent", "Most recent check-in first"],
  ["oldest", "Oldest check-in first"],
];

// Typing waits this long before the table asks the server again.
const TYPING_PAUSE_MS = 300;

/** Only the filters in use go to the server, so the query key stays stable. */
export function tableQuery(filters: TableFilters): ImportPeopleTableFilters {
  const query: ImportPeopleTableFilters = {
    likely_contractor: filters.likely_contractor,
  };
  const search = filters.search.trim();
  const visitor = filters.visitor_status.trim();
  const from =
    filters.from && toUtcNaiveDateTime(filters.from, undefined, false);
  const to = filters.to && toUtcNaiveDateTime(filters.to, undefined, true);
  if (search) query.search = search;
  if (filters.status) query.status = filters.status;
  if (filters.batch_id) query.batch_id = filters.batch_id;
  if (visitor) query.visitor_status = visitor;
  if (from) query.event_from = from;
  if (to) query.event_to = to;
  if (filters.sort !== "most") query.sort = filters.sort;
  return query;
}

/** A text box that commits after a pause in typing, or at once on Enter. */
function useTypedFilter(committed: string, commit: (value: string) => void) {
  const [text, setText] = React.useState(committed);
  const latest = React.useRef(commit);
  React.useEffect(() => {
    latest.current = commit;
  }, [commit]);
  React.useEffect(() => {
    if (text === committed) return;
    const timer = window.setTimeout(
      () => latest.current(text),
      TYPING_PAUSE_MS,
    );
    return () => window.clearTimeout(timer);
  }, [text, committed]);
  return { text, setText, flush: () => latest.current(text) };
}

type Props = {
  filters: TableFilters;
  onChange: (next: TableFilters) => void;
};

function Choice<T extends string>({
  id,
  label,
  className,
  value,
  options,
  onChange,
}: {
  id: string;
  label: string;
  className?: string;
  value: T;
  options: ReadonlyArray<readonly [T, string]>;
  onChange: (value: T) => void;
}) {
  return (
    <label htmlFor={id} className={className}>
      <span>{label}</span>
      <select
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value as T)}
      >
        {options.map(([option, text]) => (
          <option key={option} value={option}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
}

function Typed({
  id,
  label,
  type,
  value,
  onChange,
}: {
  id: string;
  label: string;
  type: "search" | "text" | "date";
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label htmlFor={id}>
      <span>{label}</span>
      <input
        id={id}
        type={type}
        autoComplete="off"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}

function useFilterState({ filters, onChange }: Props) {
  const batches = useImportBatches().data ?? [];
  const set = (patch: Partial<TableFilters>) =>
    onChange({ ...filters, ...patch });
  const search = useTypedFilter(filters.search, (value) =>
    set({ search: value }),
  );
  const visitor = useTypedFilter(filters.visitor_status, (value) =>
    set({ visitor_status: value }),
  );
  const files: Array<[string, string]> = [
    ["", "Every file"],
    ...batches.map((batch): [string, string] => [
      batch.id,
      fileOptionText(batch),
    ]),
  ];
  return { set, search, visitor, files };
}

export type CheckInDates = Pick<TableFilters, "from" | "to">;

export function DateRange({
  id,
  filters,
  set,
}: {
  id: string;
  filters: CheckInDates;
  set: (patch: Partial<CheckInDates>) => void;
}) {
  return (
    <fieldset className="import-filters__dates">
      <legend>Check-in dates</legend>
      <div className="import-filters__date-pair">
        <Typed
          id={`${id}-from`}
          label="From"
          type="date"
          value={filters.from}
          onChange={(value) => set({ from: value })}
        />
        <Typed
          id={`${id}-to`}
          label="To"
          type="date"
          value={filters.to}
          onChange={(value) => set({ to: value })}
        />
      </div>
    </fieldset>
  );
}

export function PeopleFilters(props: Props) {
  const { filters } = props;
  const id = React.useId();
  const { set, search, visitor, files } = useFilterState(props);

  return (
    <form
      className="import-filters"
      role="search"
      aria-label="Filter people"
      onSubmit={(event) => {
        event.preventDefault();
        search.flush();
        visitor.flush();
      }}
    >
      <div className="import-filters__search">
        <Typed
          id={`${id}-search`}
          label="Search by name or mobile"
          type="search"
          value={search.text}
          onChange={search.setText}
        />
      </div>
      <Choice
        id={`${id}-status`}
        label="Status"
        value={filters.status ?? ""}
        options={STATUS_OPTIONS}
        onChange={(value) => set({ status: value || null })}
      />
      <Choice
        id={`${id}-contractor`}
        label="Likely contractor"
        value={filters.likely_contractor}
        options={CONTRACTOR_OPTIONS}
        onChange={(value) => set({ likely_contractor: value })}
      />
      <Choice
        id={`${id}-file`}
        label="Source file"
        value={filters.batch_id ?? ""}
        options={files}
        onChange={(value) => set({ batch_id: value || null })}
      />
      <Typed
        id={`${id}-visitor`}
        label="Visitor status"
        type="text"
        value={visitor.text}
        onChange={visitor.setText}
      />
      <DateRange id={id} filters={filters} set={set} />
      <Choice
        id={`${id}-sort`}
        label="Sort by"
        className="import-filters__sort"
        value={filters.sort}
        options={SORT_OPTIONS}
        onChange={(value) => set({ sort: value })}
      />
    </form>
  );
}
