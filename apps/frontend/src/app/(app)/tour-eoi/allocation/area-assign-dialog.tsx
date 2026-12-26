"use client";

import { useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { allocationDemand, demandStatus } from "./allocation-demand";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { normalizeApiError } from "@/lib/api-error";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import {
  tourRolesForHost,
  type TourAllocationRole,
  type TourHost,
} from "@/lib/tour-allocation";
import { allocationSubAreaName } from "./area-path";
import { sourceDisplayName } from "./roster-review";
import { rosterAvailabilityLabel } from "./roster-availability";
import { SELECTION_LIMIT } from "./roster-selection";
import styles from "./area-assign-dialog.module.css";

type Candidate = TourAllocationWorkspace["candidates"][number];
type Target = TourAllocationWorkspace["targets"][number];
const PAGE_SIZE = 20;
const places = (count: number) =>
  `${count} ${count === 1 ? "place" : "places"}`;
const people = (count: number) =>
  `${count} ${count === 1 ? "person" : "people"}`;
const nameKey = (c: Candidate) => c.display_name.trim().toLowerCase();
const centreKey = (c: Candidate) =>
  JSON.stringify([nameKey(c), sourceDisplayName(c).toLowerCase()]);
const referenceKey = (c: Candidate) =>
  JSON.stringify([centreKey(c), c.external_reference_id]);
function duplicates(candidates: Candidate[], key: (c: Candidate) => string) {
  const seen = new Set<string>();
  const repeated = new Set<string>();
  for (const c of candidates) {
    const value = key(c);
    if (seen.has(value)) repeated.add(value);
    seen.add(value);
  }
  return repeated;
}

function sameApplicant(previous: Candidate, next?: Candidate) {
  return (
    next &&
    previous.display_name === next.display_name &&
    previous.sevadar_id === next.sevadar_id &&
    previous.external_reference_id === next.external_reference_id &&
    sourceDisplayName(previous) === sourceDisplayName(next)
  );
}

export function AreaAssignDialog({
  host,
  target,
  candidates,
  pending,
  onClose,
  onSave,
  onUseRoster,
}: {
  host: TourHost;
  target: Target;
  candidates: TourAllocationWorkspace["candidates"];
  pending: boolean;
  onClose: () => void;
  onSave: (
    ids: string[],
    role: TourAllocationRole,
    notes: string,
  ) => Promise<void>;
  onUseRoster?: () => void;
}) {
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState<Candidate[]>([]);
  const [role, setRole] = useState<TourAllocationRole>("SEVADAR");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const inFlight = useRef(false);
  const search = useRef<HTMLInputElement>(null);
  const indexed = useMemo(
    () =>
      candidates.map((c) => ({
        candidate: c,
        terms: [
          c.display_name,
          c.first_name,
          c.last_name,
          c.source_centre_name,
          sourceDisplayName(c),
          c.external_reference_id,
          c.submission_id,
          c.sevadar_id,
        ]
          .filter(Boolean)
          .join(" ")
          .toLowerCase(),
      })),
    [candidates],
  );
  const byId = useMemo(
    () => new Map(candidates.map((c) => [c.submission_id, c])),
    [candidates],
  );
  const ambiguous = useMemo(
    () => ({
      names: duplicates(candidates, nameKey),
      centres: duplicates(candidates, centreKey),
      refs: duplicates(candidates, referenceKey),
    }),
    [candidates],
  );
  function identityDetail(c: Candidate) {
    const centre = sourceDisplayName(c);
    if (!ambiguous.centres.has(centreKey(c))) return centre;
    const reference =
      c.external_reference_id && !ambiguous.refs.has(referenceKey(c))
        ? `ID ${c.external_reference_id}`
        : `EOI ${c.submission_id}`;
    return `${centre} · ${reference}`;
  }
  const matches = useMemo(() => {
    const words = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
    return indexed.filter(({ terms }) =>
      words.every((word) => terms.includes(word)),
    );
  }, [indexed, query]);
  const maxPage = Math.max(0, Math.ceil(matches.length / PAGE_SIZE) - 1);
  const shownPage = Math.min(page, maxPage);
  const offset = shownPage * PAGE_SIZE;
  const visible = matches.slice(offset, offset + PAGE_SIZE);
  const selectedIds = new Set(selected.map((c) => c.submission_id));
  const changed = new Set(
    selected
      .filter((c) => !sameApplicant(c, byId.get(c.submission_id)))
      .map((c) => c.submission_id),
  );
  const count = selected.length;
  const { remaining, warning } = allocationDemand(target, count);
  const busy = pending || saving;
  const canAssign =
    !busy && count > 0 && !changed.size && count <= SELECTION_LIMIT;
  const canAdd = !busy && count < SELECTION_LIMIT;
  const area = allocationSubAreaName(target.label, target.sub_area_name);
  function remove(id: string) {
    setSelected((old) => old.filter((c) => c.submission_id !== id));
    setError("");
  }
  async function confirm() {
    if (!canAssign || inFlight.current) return;
    inFlight.current = true;
    setSaving(true);
    setError("");
    try {
      await onSave(
        selected.map((c) => c.submission_id),
        role,
        notes,
      );
    } catch (err) {
      const message = normalizeApiError(err, {
        title: "Allocation not saved",
        description: "Review the current places and try again.",
      });
      setError(`${message.title}. ${message.description}`);
    } finally {
      inFlight.current = false;
      setSaving(false);
    }
  }

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) onClose();
      }}
    >
      <DialogContent
        initialFocus={search}
        finalFocus={false}
        showCloseButton={false}
        className={styles.dialog}
      >
        <DialogHeader>
          <DialogTitle>Assign people to {area}</DialogTitle>
          <DialogDescription>
            Choose applicants to add to this area. Their other allocations stay
            unchanged.
          </DialogDescription>
        </DialogHeader>
        <div className={styles.body}>
          <div className={styles.capacity} aria-live="polite">
            <strong>
              {demandStatus(target.required_count - target.assigned_count)}
            </strong>
            {count > 0 && !warning && (
              <span>{places(remaining)} left after allocation</span>
            )}
          </div>
          <label className={styles.field}>
            Search applicants
            <input
              ref={search}
              type="search"
              placeholder="Name, centre or ID"
              value={query}
              disabled={busy}
              onChange={(event) => {
                setQuery(event.target.value);
                setPage(0);
              }}
            />
          </label>
          {visible.length > 0 ? (
            <>
              <fieldset className={styles.options}>
                <legend className="sr-only">Eligible applicants</legend>
                {visible.map(({ candidate: c }) => {
                  const id = c.submission_id;
                  const checked = selectedIds.has(id);
                  return (
                    <label
                      className={styles.option}
                      key={id}
                      data-checked={checked || undefined}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={busy || (!checked && !canAdd)}
                        onChange={() => {
                          if (checked) remove(id);
                          else if (canAdd) {
                            setSelected((old) => [...old, c]);
                            setError("");
                          }
                        }}
                      />
                      <span>
                        <strong>{c.display_name}</strong>
                        <small>
                          {identityDetail(c)} ·{" "}
                          {rosterAvailabilityLabel(c.availability)}
                        </small>
                      </span>
                    </label>
                  );
                })}
              </fieldset>
              {maxPage > 0 && (
                <div className={styles.paging}>
                  <span aria-live="polite">
                    {offset + 1}–{offset + visible.length} of{" "}
                    {matches.length.toLocaleString()}
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    disabled={busy || shownPage === 0}
                    onClick={() => setPage(shownPage - 1)}
                  >
                    Previous
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    disabled={busy || shownPage === maxPage}
                    onClick={() => setPage(shownPage + 1)}
                  >
                    Next
                  </Button>
                </div>
              )}
            </>
          ) : (
            <p className={styles.empty}>
              {candidates.length
                ? "No applicants match this search."
                : "No eligible applicants left to add to this area."}
            </p>
          )}
          {count > 0 && (
            <section aria-label="Selected applicants">
              <div className={styles.selectedHead}>
                <strong>{count} selected</strong>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={busy}
                  onClick={() => {
                    setSelected([]);
                    setError("");
                  }}
                >
                  Clear selection
                </Button>
              </div>
              <ul className={styles.picked}>
                {selected.map((c) => (
                  <li key={c.submission_id}>
                    <button
                      type="button"
                      disabled={busy}
                      aria-label={`Remove ${c.display_name} · ${identityDetail(c)} from selection`}
                      title={identityDetail(c)}
                      onClick={() => remove(c.submission_id)}
                    >
                      {c.display_name}
                      {ambiguous.names.has(nameKey(c))
                        ? ` · ${identityDetail(c)}`
                        : ""}
                      {changed.has(c.submission_id) ? " (needs review)" : ""}
                      <span aria-hidden> ×</span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {changed.size > 0 && (
            <p role="alert">
              A selected applicant has changed or is no longer eligible. Remove
              anyone marked “needs review” before assigning.
            </p>
          )}
          {count === SELECTION_LIMIT && (
            <p role="status">
              You can assign up to {SELECTION_LIMIT} people at once.
            </p>
          )}
          <div className={styles.fields}>
            <label className={styles.field}>
              Seva role
              <select
                disabled={busy}
                value={role}
                onChange={(event) =>
                  setRole(event.target.value as TourAllocationRole)
                }
              >
                {Object.entries(tourRolesForHost(host)).map(
                  ([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ),
                )}
              </select>
            </label>
            <label className={styles.field}>
              Allocation notes (optional)
              <input
                value={notes}
                maxLength={500}
                disabled={busy}
                onChange={(event) => setNotes(event.target.value)}
              />
            </label>
          </div>
          {error && <p role="alert">{error}</p>}
        </div>
        {warning && !changed.size && (
          <InlineFeedback
            variant="warning"
            role="status"
            description={warning}
          />
        )}
        <DialogFooter className={styles.footer}>
          {onUseRoster && !count && (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={busy}
              onClick={onUseRoster}
            >
              Use roster filters
            </Button>
          )}
          <Button
            type="button"
            variant="outline"
            disabled={busy}
            onClick={onClose}
          >
            Cancel
          </Button>
          <Button
            type="button"
            disabled={!canAssign}
            onClick={() => void confirm()}
          >
            {busy ? "Assigning…" : `Assign ${people(count)}`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
