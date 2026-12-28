"use client";

import type { ImportSummary } from "@/lib/attendance-intake-api";
import { type SummaryPart, summaryParts } from "./import-copy";
import type { TableFilters } from "./people-filters";

/** The table filter a count opens: its check-ins, and whether likely contractors show. */
export type CountFilter = Pick<TableFilters, "status" | "likely_contractor">;

type Props = {
  summary: ImportSummary | undefined;
  onOpenTable: (filter: CountFilter) => void;
  /** Operators get the likely-contractor guided view; without it "Show" opens the table. */
  onShowContractors?: () => void;
  /** The screen lists likely contractors only, so the button hides them again. */
  contractorsShown: boolean;
  onHideContractors: () => void;
};

const EVERYTHING: CountFilter = { status: null, likely_contractor: "all" };
const CONTRACTORS: CountFilter = {
  status: "review",
  likely_contractor: "only",
};

function Count({
  part,
  filter,
  onOpenTable,
}: {
  part: SummaryPart;
  filter: CountFilter;
  onOpenTable: Props["onOpenTable"];
}) {
  return (
    <button
      type="button"
      className="import-count"
      onClick={() => onOpenTable(filter)}
    >
      <span className="import-count__label">{part.label}:</span>{" "}
      <strong>{part.value}</strong>
      {part.rest}
    </button>
  );
}

export function CountsStrip({
  summary,
  onOpenTable,
  onShowContractors,
  contractorsShown,
  onHideContractors,
}: Props) {
  if (!summary) return null;
  const parts = summaryParts(summary);
  const contractor = contractorsShown
    ? { ...parts.contractor, rest: " (shown)" }
    : parts.contractor;
  const showOrHide = () => {
    if (contractorsShown) onHideContractors();
    else if (onShowContractors) onShowContractors();
    else onOpenTable(CONTRACTORS);
  };
  const line = (part: SummaryPart, filter: CountFilter) => (
    <Count part={part} filter={filter} onOpenTable={onOpenTable} />
  );
  return (
    <section className="import-counts" aria-label="Check-ins in this centre">
      <ul>
        <li>{line(parts.checkIns, EVERYTHING)}</li>
        <li>{line(parts.people, EVERYTHING)}</li>
        <li>
          {line(parts.matched, { status: "matched", likely_contractor: "all" })}
        </li>
        <li className="import-counts__review">
          {line(parts.review, { status: "review", likely_contractor: "hide" })}
        </li>
        <li>
          {line(parts.already, { status: "already", likely_contractor: "all" })}
        </li>
        <li>
          {line(contractor, CONTRACTORS)}
          <span aria-hidden="true">·</span>
          <button
            type="button"
            className="import-link-button"
            onClick={showOrHide}
          >
            {contractorsShown ? "Hide" : "Show"}
          </button>
        </li>
        <li>
          {line(parts.deleted, { status: "deleted", likely_contractor: "all" })}
          <span aria-hidden="true">·</span>
          {line(parts.invalid, { status: "invalid", likely_contractor: "all" })}
        </li>
      </ul>
    </section>
  );
}
