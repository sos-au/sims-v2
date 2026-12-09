import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  SectionSurface as SimsSectionSurface,
} from "@/components/ui/material-controls";
import { useMemo, useState } from "react";
import { Pagination } from "@/components/pagination";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { normalizeApiError } from "@/lib/api-error";
import type {
  TourAllocationWorkspace,
  TourEventSevaPreview,
  TourEventSevaResult,
} from "@/lib/api-types";
import { tourRoleLabel, type TourHost } from "@/lib/tour-allocation";
import {
  useConfirmEventSeva,
  useEventSevaPreview,
  useEventSevaRoster,
} from "@/lib/tour-event-seva-api";
import { formatDisplayDate } from "@/lib/utils";
import { sourceLabel } from "./roster-review";
import dialog from "./match-dialog.module.css";
import styles from "./event-seva.module.css";

type TourEvent = TourAllocationWorkspace["events"][number];
const pageSize = 25;
const maxDays = 31;
const dayMs = 86_400_000;
const countLabel = (n: number, word: string) =>
  `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
const labelDate = (d: string) => formatDisplayDate(d) ?? d;
const dayValue = (iso: string) => Date.parse(iso + "T00:00:00Z");
type EventProps = { host: TourHost; event: TourEvent };

/** Never generate a calendar of unbounded size for an unusually long event. */
function shortCalendar(start: string, end: string) {
  const first = dayValue(start),
    last = dayValue(end);
  const count = (last - first) / dayMs + 1;
  if (!Number.isInteger(count) || count < 1 || count > maxDays) return [];
  return Array.from({ length: count }, (_, i) =>
    new Date(first + i * dayMs).toISOString().slice(0, 10),
  );
}

function DateSelection({
  start,
  end,
  selected,
  onChange,
}: {
  start: string;
  end: string;
  selected: string[];
  onChange: (dates: string[]) => void;
}) {
  const days = useMemo(() => shortCalendar(start, end), [start, end]);
  const [newDay, setNewDay] = useState("");
  const validNewDay =
    newDay >= start &&
    newDay <= end &&
    !selected.includes(newDay) &&
    selected.length < maxDays;
  return (
    <fieldset className={styles.dates}>
      <legend>Choose event days</legend>
      {days.length ? (
        <>
          <div className={styles.dateActions}>
            <span>{countLabel(selected.length, "day")} selected</span>
            <SimsActionButton
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() =>
                onChange(selected.length === days.length ? [] : days)
              }
            >
              {selected.length === days.length
                ? "Clear dates"
                : "Select all dates"}
            </SimsActionButton>
          </div>
          <div className={styles.chips}>
            {days.map((day) => (
              <label key={day}>
                <input
                  type="checkbox"
                  checked={selected.includes(day)}
                  onChange={(e) =>
                    onChange(
                      e.target.checked
                        ? [...selected, day].sort()
                        : selected.filter((d) => d !== day),
                    )
                  }
                />
                {labelDate(day)}
              </label>
            ))}
          </div>
        </>
      ) : (
        <>
          <p>
            Choose up to {maxDays} days between {labelDate(start)} and{" "}
            {labelDate(end)}.
          </p>
          <div className={styles.dateActions}>
            <label>
              Event day{" "}
              <input
                type="date"
                min={start}
                max={end}
                value={newDay}
                onChange={(e) => setNewDay(e.target.value)}
              />
            </label>
            <SimsActionButton
              type="button"
              className="btn btn-outline btn-sm"
              disabled={!validNewDay}
              onClick={() => {
                onChange([...selected, newDay].sort());
                setNewDay("");
              }}
            >
              Add date
            </SimsActionButton>
          </div>
          <div className={styles.chips}>
            {selected.map((day) => (
              <SimsActionButton
                key={day}
                type="button"
                className="btn btn-ghost btn-sm"
                aria-label={`Remove ${labelDate(day)}`}
                onClick={() => onChange(selected.filter((d) => d !== day))}
              >
                {labelDate(day)} ×
              </SimsActionButton>
            ))}
          </div>
        </>
      )}
    </fieldset>
  );
}

function ReviewRows({
  host,
  preview,
}: {
  host: TourHost;
  preview: TourEventSevaPreview;
}) {
  const [page, setPage] = useState(0);
  const [filter, setFilter] = useState("all");
  const rows = useMemo(
    () =>
      preview.rows.filter(
        (row) =>
          filter === "all" ||
          (filter === "ready"
            ? row.ready_dates.length
            : filter === "existing"
              ? row.already_assigned_dates.length
              : row.skipped_dates.length),
      ),
    [preview.rows, filter],
  );
  const labels = useMemo(
    () => new Map(preview.dates.map((d) => [d, labelDate(d)])),
    [preview.dates],
  );
  const dates = (values: string[]) =>
    values.map((d) => labels.get(d) ?? d).join(", ");
  return (
    <>
      <div className={styles.reviewBar}>
        <div>
          <h3>Review event assignments</h3>
          <p>
            {preview.ready_count.toLocaleString()} to save ·{" "}
            {preview.already_assigned_count.toLocaleString()} already assigned ·{" "}
            {preview.skipped_count.toLocaleString()} skipped
          </p>
        </div>
        <label>
          Show allocations{" "}
          <select
            value={filter}
            onChange={(e) => {
              setFilter(e.target.value);
              setPage(0);
            }}
          >
            <option value="all">All allocations</option>
            <option value="ready">Ready to save</option>
            <option value="existing">Already assigned</option>
            <option value="skipped">Skipped days</option>
          </select>
        </label>
      </div>
      <div className={styles.reviewList}>
        {!rows.length ? (
          <p>No allocations in this view.</p>
        ) : (
          <SimsRecordsTable
            className={styles.table}
            aria-label="Event seva preview"
          >
            <thead>
              <tr>
                <th>Applicant</th>
                <th>Seva area</th>
                <th>Event days</th>
              </tr>
            </thead>
            <tbody>
              {rows.slice(page * pageSize, (page + 1) * pageSize).map((row) => (
                <tr key={row.allocation_id}>
                  <td>{row.display_name}</td>
                  <td>
                    {row.area_label}{" "}
                    <small>Role: {tourRoleLabel(host, row.role)}</small>
                  </td>
                  <td>
                    {row.ready_dates.length > 0 && (
                      <div>
                        <strong>Ready:</strong> {dates(row.ready_dates)}
                      </div>
                    )}
                    {row.already_assigned_dates.length > 0 && (
                      <div>
                        <strong>Already assigned:</strong>{" "}
                        {dates(row.already_assigned_dates)}
                      </div>
                    )}
                    {row.replacements?.map((replacement, index) => (
                      <div key={`${replacement.date}:${index}`}>
                        <strong>
                          Replace {replacement.previous_area_label}:
                        </strong>{" "}
                        {labels.get(replacement.date) ?? replacement.date}
                      </div>
                    ))}
                    {row.skipped_dates.map((s) => (
                      <div key={s.date}>
                        <strong>Skipped:</strong> {labels.get(s.date) ?? s.date}{" "}
                        · {s.reason}
                      </div>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </SimsRecordsTable>
        )}
      </div>
      <div className={styles.pagination}>
        <Pagination
          page={page}
          pageSize={pageSize}
          total={rows.length}
          onPage={setPage}
        />
      </div>
    </>
  );
}

function PublishDialog({
  host,
  event,
  start,
  end,
  onViewRoster,
}: EventProps & {
  start: string;
  end: string;
  onViewRoster: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [preview, setPreview] = useState<TourEventSevaPreview | null>(null);
  const [result, setResult] = useState<TourEventSevaResult | null>(null);
  const [error, setError] = useState("");
  const review = useEventSevaPreview(host, event.id);
  const confirm = useConfirmEventSeva(host, event.id);
  const pending = review.isPending || confirm.isPending;
  const hasReplacements =
    preview?.rows.some((row) => row.replacements?.length) ?? false;
  async function getPreview() {
    setError("");
    try {
      setPreview(await review.mutateAsync(selected));
    } catch (err) {
      setError(
        normalizeApiError(err, {
          title: "Preview unavailable",
          description: "Could not preview event seva. Try again.",
        }).description,
      );
    }
  }
  async function save() {
    if (!preview || !preview.ready_count || pending) return;
    setError("");
    try {
      setResult(
        await confirm.mutateAsync({
          dates: preview.dates,
          preview_token: preview.preview_token,
          ...(hasReplacements ? { confirm_replacements: true } : {}),
        }),
      );
    } catch (err) {
      const { status, description } = normalizeApiError(err, {
        title: "Event seva not confirmed",
        description:
          "Could not confirm the result. Review again to check what was saved.",
      });
      setPreview(null);
      setError(
        status === 409
          ? "Allocations changed since your preview. Review them again before saving."
          : description,
      );
    }
  }
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (pending) return;
        setOpen(next);
        setPreview(null);
        setResult(null);
        setError("");
        setSelected(start === end ? [start] : []);
        review.reset();
        confirm.reset();
      }}
    >
      <DialogTrigger className="btn btn-primary">
        Allocate seva to event
      </DialogTrigger>
      <DialogContent className={dialog.dialog} showCloseButton={!pending}>
        <DialogHeader className={dialog.heading}>
          <DialogTitle>
            {result ? "Event seva saved" : "Allocate seva to event"}
          </DialogTitle>
          <DialogDescription>
            {event.name} · {labelDate(start)}
            {start === end ? "" : ` – ${labelDate(end)}`}
          </DialogDescription>
        </DialogHeader>
        {result ? (
          <>
            <div className={styles.body} role="status">
              <p>
                <strong>
                  {countLabel(result.created_count, "roster day")} saved.
                </strong>{" "}
                {result.already_assigned_count} already assigned ·{" "}
                {result.skipped_count} skipped.
                {!!result.replaced_count && (
                  <>
                    {" "}
                    {countLabel(
                      result.replaced_count,
                      "previous team day",
                    )}{" "}
                    replaced.
                  </>
                )}
              </p>
            </div>
            <div className={dialog.footer}>
              <SimsActionButton
                type="button"
                className="btn btn-primary"
                onClick={() => {
                  setOpen(false);
                  onViewRoster();
                }}
              >
                View event seva
              </SimsActionButton>
            </div>
          </>
        ) : (
          <>
            {preview ? (
              <>
                {hasReplacements && (
                  <p className={styles.body}>
                    This replaces the previous published team on the listed
                    dates. Manually added Seva stays in SIMS.
                  </p>
                )}
                <ReviewRows host={host} preview={preview} />
              </>
            ) : (
              <div className={styles.body}>
                <p>
                  Choose days for all planned allocations, regardless of table
                  filters. EOI date answers do not restrict these dates, even
                  when someone marked a day unavailable. Review the assignments
                  before saving.
                </p>
                <fieldset disabled={pending}>
                  <DateSelection
                    start={start}
                    end={end}
                    selected={selected}
                    onChange={(d) => {
                      setSelected(d);
                      setError("");
                    }}
                  />
                </fieldset>
              </div>
            )}
            {error && (
              <p className={styles.error} role="alert">
                {error}
              </p>
            )}
            {preview && !preview.ready_count && (
              <p className={styles.body} role="status">
                No new assignments to save for these days.
              </p>
            )}
            <div className={dialog.footer}>
              <SimsActionButton
                type="button"
                className="btn btn-ghost"
                disabled={pending}
                onClick={() => {
                  if (preview) {
                    setPreview(null);
                    setError("");
                  } else setOpen(false);
                }}
              >
                {preview ? "Change dates" : "Cancel"}
              </SimsActionButton>
              {preview ? (
                <SimsActionButton
                  type="button"
                  className="btn btn-primary"
                  disabled={pending || !preview.ready_count}
                  onClick={() => void save()}
                >
                  {confirm.isPending
                    ? "Saving…"
                    : hasReplacements
                      ? "Save and replace previous team"
                      : `Save ${countLabel(preview.ready_count, "roster day")}`}
                </SimsActionButton>
              ) : (
                <SimsActionButton
                  type="button"
                  className="btn btn-primary"
                  disabled={pending || !selected.length}
                  onClick={() => void getPreview()}
                >
                  {review.isPending
                    ? "Loading preview…"
                    : "Preview assignments"}
                </SimsActionButton>
              )}
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

function PublishedRoster({
  host,
  event,
  accessKey,
}: EventProps & { accessKey: string }) {
  const [page, setPage] = useState(0);
  const roster = useEventSevaRoster(
    host,
    event.id,
    page * pageSize,
    pageSize,
    accessKey,
  );
  if (roster.isError)
    return (
      <div role="alert">
        Could not load event seva.{" "}
        <SimsActionButton
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={() => void roster.refetch()}
        >
          Try again
        </SimsActionButton>
      </div>
    );
  if (!roster.data) return <p role="status">Loading event seva…</p>;
  const { items, total } = roster.data;
  if (!total) return <p>No event assignments have been saved yet.</p>;
  return (
    <div className={styles.roster}>
      <h3>Assigned event seva ({total.toLocaleString()})</h3>
      <div className={styles.reviewList}>
        <SimsRecordsTable
          className={styles.table}
          aria-label="Assigned event seva"
        >
          <thead>
            <tr>
              <th>Applicant</th>
              <th>Source centre</th>
              <th>Seva area</th>
              <th>Event day</th>
            </tr>
          </thead>
          <tbody>
            {items.map((row) => (
              <tr key={row.id}>
                <td>
                  <strong>{row.display_name}</strong>
                  {row.assignment_kind === "event_only" && (
                    <small>Event roster only</small>
                  )}
                  {row.needs_review && (
                    <small>Needs review – linked seva changed</small>
                  )}
                </td>
                <td>
                  {row.source_location_slug
                    ? sourceLabel(row.source_location_slug)
                    : "—"}
                </td>
                <td>
                  {row.seva_area_label}{" "}
                  <small>Role: {tourRoleLabel(host, row.role)}</small>
                </td>
                <td>{labelDate(row.service_date)}</td>
              </tr>
            ))}
          </tbody>
        </SimsRecordsTable>
      </div>
      <Pagination
        page={page}
        pageSize={pageSize}
        total={total}
        onPage={setPage}
      />
    </div>
  );
}

export function EventSeva({
  host,
  event,
  accessKey,
  canPublish,
  draftCount,
}: EventProps & {
  accessKey: string;
  canPublish: boolean;
  draftCount: number;
}) {
  const [showRoster, setShowRoster] = useState(false);
  const { start_date: start, end_date: end } = event;
  return (
    <SimsSectionSurface
      className={`card card-pad ${styles.section}`}
      aria-label="Event seva"
    >
      <div className={styles.head}>
        <div>
          <h2>Event seva</h2>
          <p>
            {event.archived || !canPublish
              ? `View assigned days and areas for ${event.name}.`
              : `Assign people from the plan to specific days in ${event.name}.`}
          </p>
        </div>
        <div className={styles.actions}>
          <SimsActionButton
            type="button"
            className="btn btn-outline"
            aria-expanded={showRoster}
            onClick={() => setShowRoster(!showRoster)}
          >
            {showRoster ? "Hide event seva" : "View event seva"}
          </SimsActionButton>
          {!event.archived &&
            canPublish &&
            draftCount > 0 &&
            start &&
            end &&
            start <= end && (
              <PublishDialog
                key={`${start}/${end}`}
                host={host}
                event={event}
                start={start}
                end={end}
                onViewRoster={() => setShowRoster(true)}
              />
            )}
        </div>
      </div>
      {!event.archived &&
        canPublish &&
        draftCount > 0 &&
        (!start || !end || start > end) && (
          <p role="note">
            Set the event’s start and end dates before assigning seva to days.
          </p>
        )}
      {showRoster && (
        <PublishedRoster host={host} event={event} accessKey={accessKey} />
      )}
    </SimsSectionSurface>
  );
}
