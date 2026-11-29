"use client";

import { useState } from "react";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";
import { Pagination } from "@/components/pagination";
import { Field, inputStyle } from "@/components/primitives";
import type { TourHost } from "@/lib/tour-allocation";
import { feedback } from "@/lib/feedback";
import {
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
    <section className={`card card-pad ${styles.section}`}>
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
          <button
            className="btn btn-ghost btn-sm"
            onClick={() => void results.refetch()}
          >
            Retry guest list
          </button>
        </p>
      ) : !results.data ? (
        <p role="status">Loading guest EOIs…</p>
      ) : results.data.items.length ? (
        <>
          <div className={styles.scroll}>
            <table className="tbl">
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
                    <td>{g.display_name ?? "Not linked"}</td>
                    <td>
                      <button
                        className="btn btn-ghost btn-sm"
                        onClick={() => setReview(g)}
                      >
                        {g.sevadar_id ? "Undo match" : "Find match"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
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
    </section>
  );
}

function FindMatch({
  host,
  guest,
  close,
}: {
  host: TourHost;
  guest: AllocationGuest;
  close: () => void;
}) {
  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<GuestMatchOption | null>(null);
  const people = useGuestMatchOptions(host, guest.id, search);
  const match = useMatchAllocationGuest(host);
  return (
    <div className={styles.editor}>
      <b>
        Find SIMS record for {guest.guest_name || "this guest"} ·{" "}
        {guest.source_centre_name || guest.source_location}
      </b>
      <form
        className={styles.controls}
        onSubmit={(e) => {
          e.preventDefault();
          setSelected(null);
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
              setTyped(e.target.value);
              setSearch("");
            }}
            placeholder="Name or ID, at least 2 characters"
          />
        </Field>
        <button className="btn btn-ghost" disabled={typed.trim().length < 2}>
          Search SIMS
        </button>
      </form>
      {search &&
        (people.isError ? (
          <p role="alert">
            Search failed.{" "}
            <button
              className="btn btn-ghost btn-sm"
              onClick={() => void people.refetch()}
            >
              Retry search
            </button>
          </p>
        ) : !people.data ? (
          <p role="status">Searching…</p>
        ) : people.data.length ? (
          <div className={styles.scroll}>
            <table className="tbl">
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
                      <button
                        className="btn btn-ghost btn-sm"
                        onClick={() => setSelected(p)}
                      >
                        Select match
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p>No matching SIMS records found.</p>
        ))}
      <div>
        <button className="btn btn-ghost btn-sm" onClick={close}>
          Close search
        </button>
      </div>
      {selected && (
        <ConfirmDialog
          open
          title="Confirm the guest’s identity"
          description={`Link the EOI for ${guest.guest_name || "this guest"} (${guest.source_centre_name || guest.source_location}) to ${selected.display_name} (${selected.source_centre_name}, ID ${selected.legacy_sevadar_id ?? selected.sevadar_id})? Only confirm if you have verified they are the same person.`}
          confirmLabel="Confirm match"
          onOpenChange={(open) => {
            if (!open) setSelected(null);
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
