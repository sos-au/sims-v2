"use client";

import { CheckIcon } from "lucide-react";
import type { IdCardStatus } from "@/lib/api-types";
import { ID_CARD_STATUS_LABEL } from "@/lib/id-card-labels";

const STATUS_ORDER: readonly IdCardStatus[] = [
  "DRAFT",
  "PRINTED",
  "ACTIVE",
  "DAMAGED",
  "REVOKED",
  "RETURNED",
  "DAMAGED_RETURNED",
  "LOST",
  "REPLACED",
  "CANCELLED",
];

/**
 * Status filter that allows several choices. No choice means every status,
 * so the list starts unfiltered.
 */
export function StatusMultiFilter({
  value,
  onChange,
}: {
  value: string[];
  onChange: (next: string[]) => void;
}) {
  function toggle(status: IdCardStatus) {
    onChange(
      value.includes(status)
        ? value.filter((item) => item !== status)
        : [...value, status],
    );
  }

  return (
    <div role="group" aria-label="Status" className="id-card-status-filter">
      <span className="id-card-status-filter__label" aria-hidden="true">
        Status
      </span>
      {STATUS_ORDER.map((status) => {
        const on = value.includes(status);
        return (
          <button
            key={status}
            type="button"
            aria-pressed={on}
            className={`chip${on ? " on" : ""}`}
            onClick={() => toggle(status)}
          >
            {on && <CheckIcon aria-hidden="true" />}
            {ID_CARD_STATUS_LABEL[status]}
          </button>
        );
      })}
    </div>
  );
}
