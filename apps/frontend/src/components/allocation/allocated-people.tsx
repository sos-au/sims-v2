"use client";

import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import { useLayoutEffect, useRef, useState, type RefObject } from "react";
import { useAllocationDemandPeople } from "@/lib/allocation-api";
import { useChangeTourAllocation } from "@/lib/tour-allocation-api";
import type { AllocationDemandPeopleResponse } from "@/lib/api-types";
import { inputStyle, roleLabel } from "@/components/primitives";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import styles from "./allocated-people.module.css";

type Basis = AllocationDemandPeopleResponse["allocation_source"];
type Person = AllocationDemandPeopleResponse["people"][number];
type Removable = { name: string; removal: NonNullable<Person["removal"]> };

export function AllocatedPeople({
  id,
  demandId,
  eventId,
  eventName,
  area,
  basis,
  onClose,
  triggerRef,
}: {
  id: string;
  demandId: string;
  eventId: string;
  eventName: string;
  area: string;
  basis: Basis;
  onClose: () => void;
  triggerRef?: RefObject<HTMLElement | null>;
}) {
  const people = useAllocationDemandPeople(demandId, basis);
  const data = people.data;
  const [confirm, setConfirm] = useState<Removable | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [search, setSearch] = useState("");
  const term = search.trim().toLocaleLowerCase();
  const visible = (data?.people ?? []).filter(
    (p) =>
      !term ||
      [p.display_name, p.centre_name].some((value) =>
        value?.toLocaleLowerCase().includes(term),
      ),
  );
  const heading = useRef<HTMLHeadingElement>(null);
  const removeTriggerId = useRef("");
  const restoreRemoveFocus = useRef(false);
  useLayoutEffect(() => {
    if (confirm || !restoreRemoveFocus.current) return;
    restoreRemoveFocus.current = false;
    (
      document.getElementById(removeTriggerId.current) || heading.current
    )?.focus();
  }, [confirm]);
  function returnToList(cancelled = false) {
    // Transfer focus before the confirmation buttons unmount. Otherwise the
    // dialog focus trap sees focus fall onto the document body and reclaims it.
    heading.current?.focus({ preventScroll: true });
    restoreRemoveFocus.current = cancelled;
    setConfirm(null);
    setBusy(false);
  }
  const same =
    data?.allocation_source === "tour_planner" &&
    !people.isError &&
    data.people.some(
      (p) =>
        confirm &&
        p.removal?.assignment_id === confirm.removal.assignment_id &&
        p.removal?.version === confirm.removal.version &&
        p.removal?.host === confirm.removal.host,
    );
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) onClose();
      }}
    >
      <DialogContent
        id={id}
        finalFocus={triggerRef}
        initialFocus={heading}
        showCloseButton={!busy}
        className={styles.panel}
      >
        <DialogHeader>
          <DialogTitle ref={heading} tabIndex={-1}>
            People allocated to {area}
          </DialogTitle>
          <DialogDescription>
            {eventName} ·{" "}
            {basis === "tour_planner" ? "Planned placements" : "Live seva"}
          </DialogDescription>
        </DialogHeader>
        {error && <p role="alert">{error}</p>}
        {notice && !people.isError && <p role="status">{notice}</p>}
        {confirm && !people.isError && data?.allocation_source === basis ? (
          <ConfirmRemoval
            choice={confirm}
            eventId={eventId}
            demandId={demandId}
            area={area}
            stale={!same}
            busy={busy}
            setBusy={setBusy}
            cancel={() => returnToList(true)}
            done={(success) => {
              if (success) setNotice(`Removed ${confirm.name} from ${area}.`);
              else
                setError(
                  "Could not remove this allocation. Review the current list before trying again.",
                );
              returnToList();
            }}
          />
        ) : people.isError ? (
          <div role="alert">
            Could not load the people for this allocation.{" "}
            <SimsActionButton
              className="btn btn-ghost btn-sm"
              type="button"
              onClick={() => void people.refetch()}
            >
              Try again
            </SimsActionButton>
          </div>
        ) : !data ? (
          <p role="status">Loading allocated people…</p>
        ) : data.allocation_source !== basis ? (
          <p role="status">
            The allocation source has changed. Refresh the allocation list to
            view the current people.
          </p>
        ) : (
          <>
            {(data.people.length > 7 || search) && (
              <label className={styles.filter}>
                Find a person
                <input
                  type="search"
                  style={inputStyle}
                  placeholder="Name or centre"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                />
              </label>
            )}
            {data.people.length > 0 && (
              <p className={styles.summary}>
                {term
                  ? `${visible.length} of ${data.people.length} shown`
                  : `${data.people.length + data.restricted_count} allocated`}
                {basis === "operational_seva" && " · Read only"}
              </p>
            )}
            {visible.length > 0 && (
              <ul aria-label="Allocated people" className={styles.people}>
                {visible.map((person, i) => (
                  <li key={person.removal?.assignment_id ?? i}>
                    <div className={styles.identity}>
                      <strong>{person.display_name}</strong>
                      <span className="muted">
                        {[
                          person.centre_name,
                          person.role &&
                            (basis === "tour_planner" &&
                            person.role === "HEAD_SEVADAR"
                              ? "Head Incharge"
                              : roleLabel(person.role)),
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    </div>
                    {basis === "tour_planner" && person.removal && (
                      <SimsActionButton
                        type="button"
                        id={id + "-remove-" + person.removal.assignment_id}
                        className="btn btn-ghost btn-sm"
                        aria-label={`Remove ${person.display_name} from ${area}`}
                        onClick={(e) => {
                          removeTriggerId.current = e.currentTarget.id;
                          setNotice("");
                          setError("");
                          setConfirm({
                            name: person.display_name,
                            removal: person.removal!,
                          });
                        }}
                      >
                        Remove
                      </SimsActionButton>
                    )}
                  </li>
                ))}
              </ul>
            )}
            {term && visible.length === 0 && data.people.length > 0 && (
              <p>
                No one matches this search.{" "}
                <button
                  className="link"
                  type="button"
                  onClick={() => setSearch("")}
                >
                  Clear search
                </button>
              </p>
            )}
            {data.restricted_count > 0 ? (
              <p className="muted">
                You don’t have access to details for {data.restricted_count}{" "}
                allocated {data.restricted_count === 1 ? "person" : "people"}.
              </p>
            ) : data.people.length === 0 ? (
              <p>No one is currently allocated to this area.</p>
            ) : null}
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

function ConfirmRemoval({
  choice,
  eventId,
  demandId,
  area,
  stale,
  busy,
  setBusy,
  cancel,
  done,
}: {
  choice: Removable;
  eventId: string;
  demandId: string;
  area: string;
  stale: boolean;
  busy: boolean;
  setBusy: (value: boolean) => void;
  cancel: () => void;
  done: (success: boolean) => void;
}) {
  const mutation = useChangeTourAllocation(choice.removal.host, eventId);
  const inFlight = useRef(false);
  async function remove() {
    if (stale || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    try {
      await mutation.mutateAsync({
        action: "bulk-delete",
        body: {
          target_id: demandId,
          assignments: [
            {
              id: choice.removal.assignment_id,
              version: choice.removal.version,
            },
          ],
        },
      });
      done(true);
    } catch {
      done(false);
    }
  }
  return (
    <div className={styles.review}>
      <strong>
        Remove {choice.name} from {area}?
      </strong>
      <p>
        This frees one planned place. Their other areas and any published event
        seva stay unchanged.
      </p>
      {stale && !busy && (
        <p role="alert">
          This allocation changed. Cancel and review the current list.
        </p>
      )}
      <div className={styles.actions}>
        <SimsActionButton
          autoFocus
          type="button"
          className="btn btn-ghost btn-sm"
          disabled={busy}
          onClick={cancel}
        >
          Cancel
        </SimsActionButton>
        <SimsActionButton
          type="button"
          className="btn btn-danger btn-sm"
          disabled={stale || busy}
          onClick={() => void remove()}
        >
          {busy ? "Removing…" : "Confirm removal"}
        </SimsActionButton>
      </div>
    </div>
  );
}
