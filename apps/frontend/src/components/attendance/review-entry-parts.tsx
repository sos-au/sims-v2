"use client";

/** Small pieces shared by the Waiting and Sent by me lists. */
import * as React from "react";
import { Badge, type BadgeKind } from "@/components/primitives";
import { Button } from "@/components/ui/button";
import type { AttendanceReviewEntryRead } from "@/lib/api-types";
import { REVIEW_PAGE_SIZE } from "@/lib/attendance-review-api";
import { attendanceSessionParts } from "@/lib/attendance-labels";
import { formatDisplayDate } from "@/lib/utils";

type Entry = AttendanceReviewEntryRead;

function limitText(limit: number | null | undefined) {
  if (limit == null) return "Back-dated";
  if (limit === 0) return "Before today";
  return limit === 1 ? "More than 1 day old" : `More than ${limit} days old`;
}

export function WhyQueued({ entry }: { entry: Entry }) {
  return (
    <div className="grid gap-1">
      {entry.back_dated && <span>{limitText(entry.limit_days)}</span>}
      {entry.over_daily_cap && <span>Over the daily limit</span>}
      {entry.possible_duplicate && (
        <Badge kind="warn">Possible duplicate</Badge>
      )}
    </div>
  );
}

export function SevadarCell({ entry }: { entry: Entry }) {
  return (
    <div className="grid">
      <strong>{entry.sevadar_name ?? "Unnamed sevadar"}</strong>
      {/* A phone column is narrow: keep the separator with the card ID so it never sits alone on a line. */}
      <span className="faint">
        <span className="whitespace-nowrap">
          {entry.card_id ?? "No card ID"}
          {entry.centre_name ? " ·" : ""}
        </span>
        {entry.centre_name ? ` ${entry.centre_name}` : ""}
      </span>
    </div>
  );
}

export function WhenCell({ entry }: { entry: Entry }) {
  return (
    <div className="grid">
      <span>{formatDisplayDate(entry.business_day)}</span>
      {/* The column is narrow on a phone: break between parts, never inside one. */}
      <span className="faint">
        {attendanceSessionParts(entry.start_time, entry.end_time, null).map(
          (part, index) => (
            <React.Fragment key={part}>
              {index > 0 && " · "}
              <span className="whitespace-nowrap">{part}</span>
            </React.Fragment>
          ),
        )}
      </span>
      <span className="faint">
        {entry.days_back === 1 ? "1 day back" : `${entry.days_back} days back`}
      </span>
    </div>
  );
}

const STATUS: Record<string, { kind: BadgeKind; label: string }> = {
  PENDING: { kind: "warn", label: "Waiting" },
  APPROVED: { kind: "ok", label: "Approved" },
  REJECTED: { kind: "danger", label: "Rejected" },
};

export function StatusBadge({ status }: { status: string }) {
  const meta = STATUS[status] ?? { kind: "gray" as const, label: status };
  return <Badge kind={meta.kind}>{meta.label}</Badge>;
}

export function Pager({
  offset,
  total,
  onChange,
}: {
  offset: number;
  total: number;
  onChange: (offset: number) => void;
}) {
  if (total <= REVIEW_PAGE_SIZE) return null;
  const last = Math.min(offset + REVIEW_PAGE_SIZE, total);
  return (
    <div className="row justify-between gap-2.5">
      <span className="faint">
        Showing {offset + 1} to {last} of {total}
      </span>
      <span className="row gap-2">
        <Button
          variant="outline"
          disabled={offset === 0}
          onClick={() => onChange(Math.max(0, offset - REVIEW_PAGE_SIZE))}
        >
          Previous page
        </Button>
        <Button
          variant="outline"
          disabled={last >= total}
          onClick={() => onChange(offset + REVIEW_PAGE_SIZE)}
        >
          Next page
        </Button>
      </span>
    </div>
  );
}

export function EmptyNote({ children }: { children: React.ReactNode }) {
  return <div className="card-pad faint">{children}</div>;
}
