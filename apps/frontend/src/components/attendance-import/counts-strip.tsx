"use client";

import type { ImportSummary } from "@/lib/attendance-intake-api";
import { checkInsText, peopleText } from "./import-copy";

type Props = {
  summary: ImportSummary | undefined;
  /** The likely-contractor view; without it the strip offers no "Show". */
  onShowContractors?: () => void;
};

function Count({ label, value }: { label: string; value: number }) {
  return (
    <div className="import-count">
      <dt>{label}</dt>
      <dd>{checkInsText(value)}</dd>
    </div>
  );
}

export function CountsStrip({ summary, onShowContractors }: Props) {
  if (!summary) return null;
  return (
    <section className="import-counts" aria-label="Check-ins in this centre">
      <dl>
        <div className="import-count import-count--review">
          <dt>To review</dt>
          <dd>
            <strong>{peopleText(summary.review_people)}</strong>
            <span>{checkInsText(summary.review_rows)}</span>
          </dd>
        </div>
        <Count label="Matched" value={summary.matched_rows} />
        <Count label="Already in SIMS" value={summary.already_recorded_rows} />
        <Count label="Deleted" value={summary.deleted_rows} />
        <Count label="Can't be read" value={summary.invalid_rows} />
      </dl>
      <p className="import-counts__hidden">
        <span>
          Likely contractor: {peopleText(summary.contractor_people)} (hidden)
        </span>
        {onShowContractors && (
          <>
            <span aria-hidden="true">·</span>
            <button
              type="button"
              className="import-link-button"
              onClick={onShowContractors}
            >
              Show
            </button>
          </>
        )}
      </p>
    </section>
  );
}
