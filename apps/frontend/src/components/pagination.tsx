"use client";

import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import * as React from "react";
import { Icon } from "@/components/icon";

/** Prev/Next pager with an "Showing X–Y of Z" summary. Renders nothing when
 *  everything fits on one page. */
export function Pagination({
  page,
  pageSize,
  total,
  isFetching,
  onPage,
  style,
}: {
  page: number;
  pageSize: number;
  total: number;
  isFetching?: boolean;
  onPage: (p: number) => void;
  style?: React.CSSProperties;
}) {
  if (total <= pageSize) return null;
  const rangeStart = total === 0 ? 0 : page * pageSize + 1;
  const rangeEnd = Math.min(total, (page + 1) * pageSize);
  return (
    <div className="row" style={{ justifyContent: "space-between", ...style }}>
      <span className="muted" style={{ fontSize: 13 }}>
        Showing <b className="tnum">{rangeStart.toLocaleString()}</b>–
        <b className="tnum">{rangeEnd.toLocaleString()}</b> of{" "}
        <b className="tnum">{total.toLocaleString()}</b>
        {isFetching && <span className="faint"> · loading…</span>}
      </span>
      <div className="row" style={{ gap: 8 }}>
        <SimsActionButton
          className="btn btn-ghost btn-sm"
          disabled={page === 0}
          onClick={() => onPage(Math.max(0, page - 1))}
        >
          <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> Previous
        </SimsActionButton>
        <SimsActionButton
          className="btn btn-ghost btn-sm"
          disabled={rangeEnd >= total}
          onClick={() => onPage(page + 1)}
        >
          Next <Icon name="chevRight" style={{ width: 15, height: 15 }} />
        </SimsActionButton>
      </div>
    </div>
  );
}
