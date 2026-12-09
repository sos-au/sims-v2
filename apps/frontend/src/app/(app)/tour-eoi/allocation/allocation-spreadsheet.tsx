"use client";

import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  SectionSurface as SimsSectionSurface,
} from "@/components/ui/material-controls";
import { Fragment, useEffect, useRef, useState } from "react";
import { Pagination } from "@/components/pagination";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { normalizeApiError } from "@/lib/api-error";
import {
  downloadAllocationSpreadsheet,
  previewAllocationSpreadsheet,
  useConfirmAllocationSpreadsheet,
} from "@/lib/allocation-spreadsheet-api";
import type { TourAvailabilityPreview } from "@/lib/api-types";
import { formatDisplayDate } from "@/lib/utils";
import type { TourHost } from "@/lib/tour-allocation";
import styles from "./allocation-spreadsheet.module.css";

const PAGE_SIZE = 15;
const datesText = (dates: string[]) =>
  dates.map((date) => formatDisplayDate(date) ?? date).join(", ") || "—";
type Identity = { host: TourHost; eventId: string; eventName: string };
const yesNo = (value?: boolean | null) =>
  value == null ? "Not yet confirmed" : value ? "Yes" : "No";

export function ReviewedAvailability({
  dates,
  tourAvailable,
  comment,
}: {
  dates?: Record<string, boolean> | null;
  tourAvailable?: boolean | null;
  comment?: string | null;
}) {
  if (dates == null && tourAvailable == null && !comment)
    return <span className="muted">Not reviewed</span>;
  const overall =
    tourAvailable == null ? null : `Tour: ${yesNo(tourAvailable)}`;
  const entries = Object.entries(dates ?? {}).sort(([a], [b]) =>
    a.localeCompare(b),
  );
  if (!entries.length && !comment)
    return (
      <span>
        {overall ? `Reviewed · ${overall}` : "Reviewed · No dates recorded"}
      </span>
    );
  const count = entries.filter(([, yes]) => yes).length;
  return (
    <details>
      <summary>
        {[
          "Reviewed",
          overall,
          count
            ? `${count} available ${count === 1 ? "date" : "dates"}`
            : entries.length
              ? "No available dates"
              : null,
          comment && "Comment",
        ]
          .filter(Boolean)
          .join(" · ")}
      </summary>
      {entries.length > 0 && (
        <ul className={styles.dates}>
          {entries.map(([date, yes]) => (
            <li key={date}>
              {formatDisplayDate(date) ?? date}:{" "}
              {yes ? "Available" : "Unavailable"}
            </li>
          ))}
        </ul>
      )}
      {comment && (
        <p className={styles.comment}>
          <strong>Review comment: </strong>
          {comment}
        </p>
      )}
    </details>
  );
}

export function AllocationSpreadsheet({
  host,
  eventId,
  eventName,
  hasRows,
}: Identity & { hasRows: boolean }) {
  const [open, setOpen] = useState(false);
  const commitLockRef = useRef(false);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const exportRequest = useRef<AbortController | null>(null);
  useEffect(() => () => exportRequest.current?.abort(), []);
  async function download() {
    if (exportRequest.current) return;
    const controller = new AbortController();
    exportRequest.current = controller;
    setError("");
    setMessage("");
    setDownloading(true);
    try {
      await downloadAllocationSpreadsheet(host, eventId, controller.signal);
    } catch (err) {
      if (!controller.signal.aborted)
        setError(
          normalizeApiError(err, {
            title: "Could not download the workbooks",
            description: "Try downloading it again.",
          }).description,
        );
    } finally {
      if (!controller.signal.aborted) setDownloading(false);
      exportRequest.current = null;
    }
  }
  return (
    <SimsSectionSurface
      className={`card card-pad ${styles.tools}`}
      aria-label="Availability workbooks"
    >
      <div>
        <h3>Availability workbooks</h3>
        <p className="muted">
          {hasRows
            ? "Download a ZIP with the master workbook and one workbook per area. Share only the relevant area workbook with each incharge."
            : "Save an area allocation to start a spreadsheet review."}
        </p>
      </div>
      <div className={styles.actions}>
        <SimsActionButton
          className="btn btn-ghost btn-sm"
          type="button"
          disabled={!hasRows || downloading}
          onClick={download}
        >
          {downloading ? "Downloading…" : "Download workbooks (.zip)"}
        </SimsActionButton>
        <Dialog
          open={open}
          onOpenChange={(value) => {
            if (!commitLockRef.current) setOpen(value);
          }}
        >
          <DialogTrigger disabled={!hasRows} className="btn btn-primary btn-sm">
            Upload workbook (.xlsx)
          </DialogTrigger>
          {open && (
            <SpreadsheetReview
              commitLockRef={commitLockRef}
              host={host}
              eventId={eventId}
              eventName={eventName}
              close={() => setOpen(false)}
              saved={(updated) => {
                setMessage(
                  `Review saved for ${updated} ${updated === 1 ? "allocation" : "allocations"}.`,
                );
                setError("");
                setOpen(false);
              }}
            />
          )}
        </Dialog>
      </div>
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
    </SimsSectionSurface>
  );
}

function SpreadsheetReview({
  host,
  eventId,
  eventName,
  close,
  saved,
  commitLockRef,
}: Identity & {
  close: () => void;
  saved: (count: number) => void;
  commitLockRef: { current: boolean };
}) {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<TourAvailabilityPreview | null>(null);
  const [loading, setLoading] = useState(false);
  const [page, setPage] = useState(0);
  const [error, setError] = useState("");
  const reader = useRef<AbortController | null>(null);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      reader.current?.abort();
    };
  }, []);
  const commit = useConfirmAllocationSpreadsheet(host, eventId);
  const busy = loading || commit.isPending;
  const choose = (next: File | null) => {
    reader.current?.abort();
    setPreview(null);
    setError("");
    setPage(0);
    setFile(null);
    setLoading(false);
    if (next && (!/\.xlsx$/i.test(next.name) || !next.size)) {
      setError(
        "Choose one master or area .xlsx workbook extracted from this event’s ZIP.",
      );
      return;
    }
    if (next && next.size > 2_000_000) {
      setError("The spreadsheet must be 2 MB or smaller.");
      return;
    }
    setFile(next);
  };
  async function reviewFile() {
    if (!file || busy || commitLockRef.current) return;
    reader.current?.abort();
    const controller = new AbortController();
    reader.current = controller;
    setLoading(true);
    setPreview(null);
    setError("");
    setPage(0);
    try {
      const result = await previewAllocationSpreadsheet(
        host,
        eventId,
        file,
        controller.signal,
      );
      if (!controller.signal.aborted) setPreview(result);
    } catch (err) {
      if (!controller.signal.aborted)
        setError(
          normalizeApiError(err, {
            title: "Could not preview changes",
            description:
              "Use the spreadsheet downloaded for this event and try again.",
          }).description,
        );
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }
  async function confirm() {
    if (
      !file ||
      !preview?.changes.length ||
      !preview.preview_token ||
      busy ||
      commitLockRef.current
    )
      return;
    commitLockRef.current = true;
    setError("");
    try {
      const result = await commit.mutateAsync({
        file,
        token: preview.preview_token,
      });
      if (mounted.current) saved(result.updated);
    } catch (err) {
      if (mounted.current) {
        const problem = normalizeApiError(err, {
          title: "Review not confirmed",
          description:
            "Check the latest review and preview the spreadsheet again.",
        });
        setPreview(null);
        setError(problem.description);
      }
    } finally {
      commitLockRef.current = false;
    }
  }
  return (
    <DialogContent
      className={styles.dialog}
      showCloseButton={!commit.isPending}
    >
      <DialogHeader>
        <DialogTitle>Review workbook changes</DialogTitle>
        <DialogDescription>
          {eventName} · Upload one edited master or area workbook from the ZIP.
          Set overall tour availability to Yes or No. It starts blank until
          first confirmed. Review the prefilled dates separately. Use Comments
          for an optional review comment (up to 500 characters); clear the cell
          to remove the comment. This does not change planner notes, the
          original EOI, area allocations or published seva.
        </DialogDescription>
      </DialogHeader>
      <label>
        Master or area workbook (.xlsx)
        <input
          type="file"
          accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          disabled={busy}
          onChange={(e) => choose(e.target.files?.[0] ?? null)}
        />
      </label>
      {error && <p role="alert">{error}</p>}
      {preview &&
        (preview.changes.length ? (
          <div className={styles.review}>
            <p>
              <strong>
                {preview.changes.length}{" "}
                {preview.changes.length === 1 ? "allocation" : "allocations"} to
                review
              </strong>
              . A person with no available dates keeps their area.
            </p>
            <SimsRecordsTable className="tbl" aria-label="Workbook changes">
              <thead>
                <tr>
                  <th>Applicant</th>
                  <th>Area</th>
                  <th>Overall tour availability</th>
                  <th>Dates marked available</th>
                  <th>Dates marked unavailable</th>
                </tr>
              </thead>
              <tbody>
                {preview.changes
                  .slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE)
                  .map((row) => (
                    <Fragment key={row.allocation_id}>
                      <tr>
                        <td>{row.display_name}</td>
                        <td>{row.area}</td>
                        <td>
                          {(row.tour_available_before ?? null) ===
                          (row.tour_available_after ?? null)
                            ? "Unchanged"
                            : `${yesNo(row.tour_available_before)} → ${yesNo(row.tour_available_after)}`}
                        </td>
                        <td>{datesText(row.added_dates)}</td>
                        <td>{datesText(row.removed_dates)}</td>
                      </tr>
                      {(row.comment_before ?? "") !==
                        (row.comment_after ?? "") && (
                        <tr
                          aria-label={`Comment change for ${row.display_name}, ${row.area}`}
                        >
                          <td colSpan={5} className={styles.commentCell}>
                            <strong>
                              {!row.comment_before
                                ? "Comment added"
                                : !row.comment_after
                                  ? "Comment cleared"
                                  : "Comment updated"}
                            </strong>
                            {row.comment_before && (
                              <div className={styles.comment}>
                                <span className="muted">Before: </span>
                                {row.comment_before}
                              </div>
                            )}
                            {row.comment_after && (
                              <div className={styles.comment}>
                                <span className="muted">After: </span>
                                {row.comment_after}
                              </div>
                            )}
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
              </tbody>
            </SimsRecordsTable>
            <Pagination
              page={page}
              pageSize={PAGE_SIZE}
              total={preview.changes.length}
              onPage={setPage}
            />
          </div>
        ) : (
          <p role="status">No changes to save.</p>
        ))}
      <DialogFooter>
        <SimsActionButton
          className="btn btn-ghost btn-sm"
          type="button"
          disabled={commit.isPending}
          onClick={close}
        >
          Cancel
        </SimsActionButton>
        {preview?.changes.length ? (
          <SimsActionButton
            className="btn btn-primary btn-sm"
            type="button"
            disabled={busy || !preview.preview_token}
            onClick={confirm}
          >
            {commit.isPending ? "Saving…" : "Confirm changes"}
          </SimsActionButton>
        ) : (
          !preview && (
            <SimsActionButton
              className="btn btn-primary btn-sm"
              type="button"
              disabled={!file || busy}
              onClick={reviewFile}
            >
              {loading ? "Checking spreadsheet…" : "Preview changes"}
            </SimsActionButton>
          )
        )}
      </DialogFooter>
    </DialogContent>
  );
}
