import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
} from "@/components/ui/material-controls";
import { useMemo, useRef, useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Pagination } from "@/components/pagination";
import { Field, inputStyle } from "@/components/primitives";
import { normalizeApiError } from "@/lib/api-error";
import type {
  TourContactMatchConfirm,
  TourContactMatchPreview,
} from "@/lib/api-types";
import type { TourHost } from "@/lib/tour-allocation";
import {
  useTourContactMatches,
  type useConfirmTourContactMatches,
} from "@/lib/tour-allocation-api";
import { sourceLabel } from "./roster-review";
import styles from "./match-dialog.module.css";

type Row = TourContactMatchPreview["rows"][number];
type Pair = TourContactMatchConfirm["pairs"][number];
type Props = {
  host: TourHost;
  location: string;
  confirm: ReturnType<typeof useConfirmTourContactMatches>;
};
const pageSize = 20;
// Same per-request limit as TourContactMatchConfirm.pairs on the API.
const confirmLimit = 5_000;
const resultFilters = [
  ["all", "All contacts"],
  ["ready", "Exact matches ready to confirm"],
  ["needsReview", "Needs review"],
  ["linked", "Already linked"],
] as const;
type ResultFilter = (typeof resultFilters)[number][0];
const labels = {
  ready: "Exact match",
  linked: "Already linked",
  incomplete: "Missing contact details",
  no_match: "No match",
  possible: "Partial match",
  ambiguous: "Ambiguous match",
  sangat_only: "Sangat record only",
  conflict: "Conflicting records",
} satisfies Record<Row["status"], string>;

function reviewedPair(row: Row): Pair | null {
  return row.status === "ready" && row.match && row.review_token
    ? {
        submission_id: row.submission_id,
        sevadar_id: row.match.sevadar_id,
        review_token: row.review_token,
      }
    : null;
}

function phoneHint(raw: Row["phone_number"]) {
  const digits = raw?.replace(/\D/g, "");
  return digits && digits.length >= 4
    ? `Phone ending in ${digits.slice(-4)}`
    : raw
      ? "Phone supplied"
      : "No phone supplied";
}

export function ContactMatchReview(props: Props) {
  const [open, setOpen] = useState(false);
  return (
    <section className={styles.intro}>
      <div>
        <h3>Review imported contacts</h3>
        <p>
          Compare contacts already imported for {sourceLabel(props.location)}{" "}
          with SIMS.
        </p>
      </div>
      <Dialog
        open={open}
        onOpenChange={(next) => {
          if (props.confirm.isPending) return;
          props.confirm.reset();
          setOpen(next);
        }}
      >
        <DialogTrigger className="btn btn-outline">
          Review SIMS matches
        </DialogTrigger>
        <DialogContent
          className={styles.dialog}
          showCloseButton={!props.confirm.isPending}
        >
          <DialogHeader className={styles.heading}>
            <DialogTitle>Review SIMS matches</DialogTitle>
            <DialogDescription>
              {sourceLabel(props.location)} · Compare the applicant with the
              SIMS record. Confirming a match links their history; it does not
              assign seva.
            </DialogDescription>
          </DialogHeader>
          {open && <MatchPreview {...props} />}
        </DialogContent>
      </Dialog>
    </section>
  );
}

function MatchPreview({ host, location, confirm }: Props) {
  const preview = useTourContactMatches(host, location);
  const [filter, setFilter] = useState<ResultFilter>("all");
  const [requestedPage, setPage] = useState(0);
  const focusNextPage = useRef(false);
  // Only an explicit whole-list selection follows the planner between pages.
  // Both scopes belong to one source, result filter and preview revision.
  const [selection, setSelection] = useState<{
    version: number;
    scope: "page" | "results";
    tokens: Set<string>;
  } | null>(null);
  const rows = preview.data?.rows;
  const groups = useMemo(() => {
    const result: Record<ResultFilter, Row[]> = {
      all: rows ?? [],
      ready: [],
      needsReview: [],
      linked: [],
    };
    for (const row of result.all) {
      const group =
        row.status === "ready" || row.status === "linked"
          ? row.status
          : "needsReview";
      result[group].push(row);
    }
    return result;
  }, [rows]);
  const exact = groups.ready.length;
  const filtered = groups[filter];
  const page = Math.min(
    requestedPage,
    Math.max(0, Math.ceil(filtered.length / pageSize) - 1),
  );
  const pageRows = filtered.slice(page * pageSize, (page + 1) * pageSize);
  const ready = pageRows.map(reviewedPair).filter((p): p is Pair => p !== null);
  const allReady = useMemo(
    () => filtered.map(reviewedPair).filter((p): p is Pair => p !== null),
    [filtered],
  );
  const current =
    selection?.version === preview.dataUpdatedAt ? selection : null;
  const checked = current?.tokens;
  const selected = (current?.scope === "results" ? allReady : ready).filter(
    (pair) => checked?.has(pair.review_token),
  );
  const pageSelected = ready.filter((pair) =>
    checked?.has(pair.review_token),
  ).length;
  const canSelectAcrossPages = allReady.length > ready.length;
  const overLimit = selected.length > confirmLimit;
  const disabled = preview.isFetching || confirm.isPending;
  const selectTokens = (
    tokens: Set<string>,
    scope = current?.scope ?? "page",
  ) => setSelection({ version: preview.dataUpdatedAt, scope, tokens });
  return (
    <div className={styles.results}>
      {confirm.isError && (
        <p role="alert">
          {
            normalizeApiError(confirm.error, {
              title: "Could not confirm matches",
              description: "The confirmation could not be verified.",
            }).description
          }{" "}
          Review the current matches before confirming again.
        </p>
      )}
      {confirm.data && (
        <p role="status">
          {confirm.data.confirmed}{" "}
          {confirm.data.confirmed === 1 ? "link confirmed" : "links confirmed"}{" "}
          for {sourceLabel(location)}.
        </p>
      )}
      {preview.isError ||
      (preview.data && preview.data.location !== location) ? (
        <p role="alert">
          Could not load current matches for {sourceLabel(location)}.{" "}
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => void preview.refetch()}
          >
            Retry preview
          </SimsActionButton>
        </p>
      ) : !rows ? (
        <p role="status">Checking imported contacts…</p>
      ) : rows.length === 0 ? (
        <p>No imported contacts to review for {sourceLabel(location)}.</p>
      ) : (
        <>
          <div className={styles.toolbar}>
            <p>
              <strong>
                {rows.length} imported{" "}
                {rows.length === 1 ? "contact" : "contacts"}
              </strong>
              <br />
              {exact} exact {exact === 1 ? "match" : "matches"} by first name,
              last name and phone.
            </p>
            <Field label="Filter match results">
              <select
                style={inputStyle}
                value={filter}
                disabled={confirm.isPending}
                onChange={(e) => {
                  setSelection(null);
                  setPage(0);
                  setFilter(e.target.value as ResultFilter);
                }}
              >
                {resultFilters.map(([key, name]) => (
                  <option key={key} value={key}>
                    {name} ({groups[key].length})
                  </option>
                ))}
              </select>
            </Field>
          </div>
          {(ready.length > 1 || canSelectAcrossPages) && (
            <div className={styles.bulkBar}>
              {ready.length > 0 && (
                <label>
                  <input
                    type="checkbox"
                    disabled={disabled}
                    checked={pageSelected === ready.length}
                    ref={(box) => {
                      if (box)
                        box.indeterminate =
                          pageSelected > 0 && pageSelected < ready.length;
                    }}
                    onChange={(e) => {
                      const next = new Set(checked);
                      for (const p of ready) {
                        if (e.target.checked) next.add(p.review_token);
                        else next.delete(p.review_token);
                      }
                      selectTokens(next);
                    }}
                  />
                  Select all {ready.length} exact{" "}
                  {ready.length === 1 ? "match" : "matches"} on this page
                </label>
              )}
              {canSelectAcrossPages && (
                <SimsActionButton
                  type="button"
                  className="btn btn-outline btn-sm"
                  disabled={disabled || selected.length === allReady.length}
                  onClick={() =>
                    selectTokens(
                      new Set(allReady.map((p) => p.review_token)),
                      "results",
                    )
                  }
                >
                  Select all {allReady.length} exact{" "}
                  {allReady.length === 1 ? "match" : "matches"}
                </SimsActionButton>
              )}
              {current?.scope === "results" && selected.length > 0 && (
                <>
                  <span role="status">
                    {selected.length} selected across all pages
                  </span>
                  <SimsActionButton
                    type="button"
                    className="btn btn-ghost btn-sm"
                    disabled={disabled}
                    onClick={() => setSelection(null)}
                  >
                    Clear selection
                  </SimsActionButton>
                </>
              )}
            </div>
          )}
          {overLimit && (
            <p role="note">
              Confirm up to {confirmLimit.toLocaleString()} matches at a time.{" "}
              <SimsActionButton
                type="button"
                className="btn btn-outline btn-sm"
                disabled={disabled}
                onClick={() =>
                  selectTokens(
                    new Set(
                      selected
                        .slice(0, confirmLimit)
                        .map((p) => p.review_token),
                    ),
                    "results",
                  )
                }
              >
                Select the first {confirmLimit.toLocaleString()} instead
              </SimsActionButton>
            </p>
          )}
          {!pageRows.length ? (
            <p className={styles.message}>No contacts in this group.</p>
          ) : (
            <div
              className={styles.scrollBody}
              key={filter + ":" + page}
              tabIndex={0}
              role="region"
              aria-label="Contact results"
              ref={(list) => {
                if (list && focusNextPage.current) {
                  focusNextPage.current = false;
                  list.focus({ preventScroll: true });
                }
              }}
            >
              <SimsRecordsTable
                className={styles.comparison}
                aria-label="Contact comparisons"
              >
                <thead>
                  <tr>
                    {[
                      "Select",
                      "EOI applicant",
                      "SIMS record",
                      "Match result",
                    ].map((label) => (
                      <th scope="col" key={label}>
                        {label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {pageRows.map((row) => {
                    const pair = reviewedPair(row);
                    const name =
                      [row.first_name, row.last_name]
                        .filter(Boolean)
                        .join(" ") || "Unnamed applicant";
                    const isChecked = !!(
                      pair && checked?.has(pair.review_token)
                    );
                    return (
                      <tr
                        key={row.submission_id}
                        className={isChecked ? styles.selected : undefined}
                      >
                        <td data-label={pair ? "Select" : undefined}>
                          {pair ? (
                            <label className={styles.rowCheck}>
                              <input
                                type="checkbox"
                                checked={isChecked}
                                disabled={disabled}
                                aria-label={`Select match for ${name}, EOI ${row.reference}`}
                                onChange={(e) => {
                                  const next = new Set(checked);
                                  if (e.target.checked)
                                    next.add(pair.review_token);
                                  else next.delete(pair.review_token);
                                  selectTokens(next);
                                }}
                              />
                            </label>
                          ) : null}
                        </td>
                        <td data-label="EOI applicant">
                          <strong className={styles.name}>{name}</strong>
                          <span className={styles.metadata}>
                            EOI {row.reference}
                          </span>
                          <span className={styles.metadata}>
                            {phoneHint(row.phone_number)}
                          </span>
                        </td>
                        <td data-label="SIMS record">
                          {row.match ? (
                            <>
                              <strong className={styles.name}>
                                {row.match.display_name}
                              </strong>
                              <span className={styles.metadata}>
                                {row.match.centre_name}
                              </span>
                            </>
                          ) : (
                            "No confirmed profile"
                          )}
                        </td>
                        <td data-label="Match result">
                          <strong className={styles.status}>
                            {labels[row.status]}
                          </strong>
                          {row.status !== "ready" && (
                            <span className={styles.reason}>{row.reason}</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </SimsRecordsTable>
            </div>
          )}
          {pageRows.length > 0 && (
            <footer className={styles.footer}>
              <fieldset
                className={styles.pager}
                aria-label="Result pages"
                disabled={confirm.isPending}
              >
                {filtered.length > pageSize ? (
                  <Pagination
                    page={page}
                    pageSize={pageSize}
                    total={filtered.length}
                    onPage={(n) => {
                      if (!confirm.isPending) {
                        focusNextPage.current = true;
                        if (current?.scope !== "results") setSelection(null);
                        setPage(n);
                      }
                    }}
                  />
                ) : (
                  `${filtered.length} ${filtered.length === 1 ? "contact" : "contacts"}`
                )}
              </fieldset>
              {(ready.length > 0 || selected.length > 0) && (
                <SimsActionButton
                  type="button"
                  className={`btn btn-primary ${styles.confirm}`}
                  disabled={disabled || !selected.length || overLimit}
                  onClick={() => {
                    if (selected.length && !disabled && !overLimit) {
                      setSelection(null);
                      confirm.mutate({ location, pairs: selected });
                    }
                  }}
                >
                  {confirm.isPending
                    ? "Confirming matches…"
                    : `Confirm ${selected.length} selected ${selected.length === 1 ? "match" : "matches"}`}
                </SimsActionButton>
              )}
            </footer>
          )}
        </>
      )}
    </div>
  );
}
