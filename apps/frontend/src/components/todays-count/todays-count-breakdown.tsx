"use client";

import * as React from "react";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import { ScrollCue } from "@/components/scroll-cue";
import {
  type SlotMinutes,
  type TodaysCountBreakdown as Breakdown,
  type TodaysCountSlot,
} from "@/lib/todays-count-api";
import { FlowChart } from "./flow-chart";
import { slotLabel } from "./todays-count-format";
import { useLastGood } from "./use-last-good";

const SLOT_CHOICES: { value: SlotMinutes; label: string }[] = [
  { value: 30, label: "30 min" },
  { value: 60, label: "1 hour" },
];

/** The slot switch, chart and table, from the reply that also feeds the cards. */
export function TodaysCountBreakdown({
  data,
  failed,
  slotMinutes,
  onSlotMinutes,
}: {
  data: Breakdown | undefined;
  failed: boolean;
  slotMinutes: SlotMinutes;
  onSlotMinutes: (next: SlotMinutes) => void;
}) {
  const titleId = React.useId();
  const last = useLastGood(data);
  // Until the first reply, the line under the cards says what is happening.
  if (!last) return null;
  const current = last.slot_minutes === slotMinutes ? last : null;

  return (
    <section className="todays-count-breakdown" aria-labelledby={titleId}>
      <div className="todays-count-breakdown-head">
        <h2 className="sr-only" id={titleId}>
          Breakdown
        </h2>
        <ToggleButtonGroup
          className="todays-count-slots"
          aria-label="Slot size"
          value={slotMinutes}
          exclusive
          color="primary"
          size="small"
          onChange={(_, next: SlotMinutes | null) => {
            if (next !== null) onSlotMinutes(next);
          }}
        >
          {SLOT_CHOICES.map(({ value, label }) => (
            <ToggleButton key={value} type="button" value={value}>
              {label}
            </ToggleButton>
          ))}
        </ToggleButtonGroup>
      </div>
      <BreakdownBody data={current} failed={failed} />
    </section>
  );
}

function BreakdownBody({
  data,
  failed,
}: {
  data: Breakdown | null;
  failed: boolean;
}) {
  if (!data) {
    return (
      <p className="todays-count-quiet" role="status">
        {failed
          ? "Could not load the breakdown. Trying again."
          : "Loading the breakdown…"}
      </p>
    );
  }
  // A failed refresh keeps these figures; the line under the cards says so.
  if (data.slots.length === 0) {
    return <p className="todays-count-quiet">No check-ins yet today.</p>;
  }
  return (
    <>
      <FlowChart slots={data.slots} />
      <SlotTable slots={data.slots} />
    </>
  );
}

const count = (value: number) => value.toLocaleString("en-AU");

function SlotTable({ slots }: { slots: TodaysCountSlot[] }) {
  return (
    <div className="todays-count-ledger">
      <ScrollCue label="Breakdown table">
        <table className="tbl tbl-static todays-count-table">
          <thead>
            <tr>
              <th scope="col">Slot</th>
              <th scope="col">Check-ins</th>
              <th scope="col">Check-outs</th>
              <th scope="col">Currently on site</th>
              <th scope="col">Checked in so far</th>
            </tr>
          </thead>
          <tbody>
            {slots.map((slot) => (
              <tr
                key={slot.slot_start}
                data-current={slot.in_progress ? "true" : undefined}
              >
                <th scope="row">
                  <span>{slotLabel(slot)}</span>
                  {slot.in_progress ? (
                    <span className="badge indigo">so far</span>
                  ) : null}
                </th>
                <td>{count(slot.check_ins)}</td>
                <td>{count(slot.check_outs)}</td>
                <td>{count(slot.currently_on_site)}</td>
                <td>{count(slot.checked_in_so_far)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </ScrollCue>
    </div>
  );
}
