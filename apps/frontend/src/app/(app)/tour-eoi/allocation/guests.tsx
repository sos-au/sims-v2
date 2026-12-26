"use client";

import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  SectionSurface as SimsSectionSurface,
} from "@/components/ui/material-controls";
import { useState } from "react";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";
import { Pagination } from "@/components/pagination";
import { Field, inputStyle } from "@/components/primitives";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { normalizeApiError } from "@/lib/api-error";
import { tourHosts, type TourHost } from "@/lib/tour-allocation";
import { feedback } from "@/lib/feedback";
import {
  useAllocationGuest,
  useAllocationGuests,
  useGuestMatchOptions,
  useMatchAllocationGuest,
  guestPageSize,
  type GuestStatus,
  type AllocationGuest,
  type GuestMatchOption,
} from "@/lib/tour-allocation-guests-api";
import styles from "./workspace.module.css";

export function GuestReconciliation({ host }: { host: TourHost }) {
  const [status, setStatus] = useState<GuestStatus>("unmatched");
  const [page, setPage] = useState(0);
  const [review, setReview] = useState<AllocationGuest | null>(null);
  const results = useAllocationGuests(host, status, page);
  const undo = useMatchAllocationGuest(host);
  const total = results.data?.total ?? 0;
  if (results.data && page > 0 && page * guestPageSize >= total)
    setPage(Math.max(0, Math.ceil(total / guestPageSize) - 1));
  return (
    <SimsSectionSurface className={`card card-pad ${styles.section}`}>
      <h2>Guest EOI reconciliation</h2>
      <p className="muted">
        A guest can be allocated without a SIMS match. To add local attendance
        and seva history, verify the person’s identity before linking their EOI.
      </p>
      <Field label="Guest list">
        <select
          style={inputStyle}
          value={status}
          onChange={(e) => {
            setReview(null);
            setPage(0);
            setStatus(e.target.value as GuestStatus);
          }}
        >
          <option value="unmatched">Awaiting a match</option>
          <option value="matched">Manually matched</option>
        </select>
      </Field>
      {results.isError ? (
        <p role="alert">
          Could not load guest EOIs.{" "}
          <SimsActionButton
            className="btn btn-ghost btn-sm"
            onClick={() => void results.refetch()}
          >
            Retry guest list
          </SimsActionButton>
        </p>
      ) : !results.data ? (
        <p role="status">Loading guest EOIs…</p>
      ) : results.data.items.length ? (
        <>
          <div className={styles.scroll}>
            <SimsRecordsTable className="tbl">
              <thead>
                <tr>
                  <th>Guest</th>
                  <th>EOI centre</th>
                  <th>SIMS match</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {results.data.items.map((g) => (
                  <tr key={g.id}>
                    <td>{g.guest_name || "Unnamed guest"}</td>
                    <td>{g.source_centre_name || g.source_location}</td>
                    <td>
                      {g.display_name ??
                        (g.is_linked || g.sevadar_id
                          ? "Linked profile unavailable"
                          : "Not linked")}
                    </td>
                    <td>
                      {g.is_linked && !g.sevadar_id ? (
                        "—"
                      ) : (
                        <SimsActionButton
                          className="btn btn-ghost btn-sm"
                          onClick={() => setReview(g)}
                        >
                          {g.sevadar_id ? "Undo match" : "Find match"}
                        </SimsActionButton>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </SimsRecordsTable>
          </div>
          <Pagination
            page={page}
            pageSize={guestPageSize}
            total={total}
            onPage={(p) => {
              setReview(null);
              setPage(p);
            }}
          />
        </>
      ) : (
        <p>
          {status === "matched"
            ? "No manually matched guests."
            : "No guest EOIs awaiting a match."}
        </p>
      )}
      {review && !review.sevadar_id && (
        <FindMatch
          key={review.id}
          host={host}
          guest={review}
          close={() => setReview(null)}
        />
      )}
      {review?.sevadar_id && (
        <ConfirmDialog
          open
          destructive
          title="Undo this guest match?"
          description={`Unlink the EOI for ${review.guest_name || "this guest"} from ${review.display_name}. Their EOI and draft allocations will be kept, without the linked SIMS history.`}
          confirmLabel="Undo guest match"
          onOpenChange={(open) => {
            if (!open) setReview(null);
          }}
          pending={undo.isPending}
          onConfirm={async () => {
            await undo.mutateAsync({ guest: review, sevadarId: null });
            feedback.success("Guest match removed");
          }}
        />
      )}
    </SimsSectionSurface>
  );
}

export function RosterGuestMatchDialog({
  host,
  guestId,
  guestName,
  onClose,
}: {
  host: TourHost;
  guestId: string;
  guestName: string;
  onClose: () => void;
}) {
  const review = useAllocationGuest(host, guestId);
  const guest = review.data;
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>Find SIMS match</DialogTitle>
          <DialogDescription>
            {guestName} · Verify the guest’s identity before linking their SIMS
            history. Matching does not assign or remove seva.
          </DialogDescription>
        </DialogHeader>
        {review.isError ? (
          <div role="alert">
            <p>
              {
                normalizeApiError(review.error, {
                  title: "Could not load guest details",
                  description: "Could not load this guest for matching.",
                }).description
              }
            </p>
            <SimsActionButton
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => void review.refetch()}
            >
              Retry guest details
            </SimsActionButton>
          </div>
        ) : !guest ? (
          <p role="status">Loading guest details…</p>
        ) : guest.is_linked || guest.sevadar_id ? (
          <p role="status">
            This guest is already linked
            {guest.display_name
              ? " to " + guest.display_name
              : " to a SIMS record"}
            .
          </p>
        ) : (
          <FindMatch
            key={guest.id}
            host={host}
            guest={guest}
            initialSearch={(guest.guest_name || guestName).slice(0, 80)}
            close={onClose}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function FindMatch({
  host,
  guest,
  close,
  initialSearch = "",
}: {
  host: TourHost;
  guest: AllocationGuest;
  close: () => void;
  initialSearch?: string;
}) {
  const [typed, setTyped] = useState(initialSearch);
  const [search, setSearch] = useState("");
  const [selection, setSelection] = useState<{
    person: GuestMatchOption;
    revision: string;
  } | null>(null);
  const selected =
    selection && selection.revision === guest.revision
      ? selection.person
      : null;
  const people = useGuestMatchOptions(host, guest.id, search);
  const match = useMatchAllocationGuest(host);
  const source = guest.source_centre_name || guest.source_location;
  const hostName = tourHosts[host].name;
  const searchArea =
    guest.source_location === host || source === hostName
      ? hostName
      : `${source} and the ${hostName} tour host`;
  return (
    <div className={styles.editor}>
      <b>
        Find SIMS record for {guest.guest_name || "this guest"} · {source}
      </b>
      <p className="muted">Searching active SIMS records in {searchArea}.</p>
      <form
        className={styles.controls}
        onSubmit={(e) => {
          e.preventDefault();
          setSelection(null);
          setSearch(typed.trim());
        }}
      >
        <Field label="Search active sevadars">
          <input
            type="search"
            style={inputStyle}
            value={typed}
            maxLength={80}
            onChange={(e) => {
              setSelection(null);
              setTyped(e.target.value);
              setSearch("");
            }}
            placeholder="Name or ID, at least 2 characters"
          />
        </Field>
        <SimsActionButton
          className="btn btn-ghost"
          disabled={typed.trim().length < 2}
        >
          Search SIMS
        </SimsActionButton>
      </form>
      {search &&
        (people.isError ? (
          <p role="alert">
            Search failed.{" "}
            <SimsActionButton
              className="btn btn-ghost btn-sm"
              onClick={() => void people.refetch()}
            >
              Retry search
            </SimsActionButton>
          </p>
        ) : !people.data ? (
          <p role="status">Searching…</p>
        ) : people.data.length ? (
          <div className={styles.scroll}>
            <SimsRecordsTable className="tbl">
              <thead>
                <tr>
                  <th>SIMS sevadar</th>
                  <th>Sevadar ID</th>
                  <th>Home centre</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {people.data.map((p) => (
                  <tr key={p.sevadar_id}>
                    <td>{p.display_name}</td>
                    <td>{p.legacy_sevadar_id ?? "—"}</td>
                    <td>{p.source_centre_name}</td>
                    <td>
                      <SimsActionButton
                        className="btn btn-ghost btn-sm"
                        onClick={() =>
                          setSelection({ person: p, revision: guest.revision })
                        }
                      >
                        Select match
                      </SimsActionButton>
                    </td>
                  </tr>
                ))}
              </tbody>
            </SimsRecordsTable>
          </div>
        ) : (
          <p role="status">
            No active SIMS records match “{search}” in {searchArea}. Try a
            shorter name or a SIMS ID.
          </p>
        ))}
      <div>
        <SimsActionButton className="btn btn-ghost btn-sm" onClick={close}>
          Close search
        </SimsActionButton>
      </div>
      {selection && !selected && (
        <p role="alert">
          This guest’s EOI changed. Select a match again to review the updated
          record.
        </p>
      )}
      {selected && (
        <ConfirmDialog
          open
          title="Confirm the guest’s identity"
          description={`Link the EOI for ${guest.guest_name || "this guest"} (${guest.source_centre_name || guest.source_location}) to ${selected.display_name} (${selected.source_centre_name}, ID ${selected.legacy_sevadar_id ?? selected.sevadar_id})? Only confirm if you have verified they are the same person.`}
          confirmLabel="Confirm match"
          onOpenChange={(open) => {
            if (!open) setSelection(null);
          }}
          pending={match.isPending}
          onConfirm={async () => {
            await match.mutateAsync({ guest, sevadarId: selected.sevadar_id });
            feedback.success("Guest EOI linked");
            close();
          }}
        />
      )}
    </div>
  );
}
