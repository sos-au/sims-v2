"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Field, inputStyle } from "@/components/primitives";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  expectedSources,
  tourHosts,
  mayAllocateTour,
  type TourHost,
} from "@/lib/tour-allocation";
import {
  useStartedTourAllocations,
  useTourAllocation,
  useTourAllocationSetup,
} from "@/lib/tour-allocation-api";
import { AllocationRoster } from "./roster";
import { GuestReconciliation } from "./guests";
import styles from "./flow.module.css";

const setupPath = "/tour-eoi/allocation";
const eventPath = (host: TourHost, eventId: string) =>
  `${setupPath}/${host}/${encodeURIComponent(eventId)}`;

function AllocationAccess({ children }: { children: ReactNode }) {
  const { user, isLoading } = useCurrentUser();
  if (isLoading) return <p role="status">Checking allocation access…</p>;
  if (!mayAllocateTour(user))
    return (
      <section className="page">
        <h1 className="title">No allocation access</h1>
        <p>
          This workspace requires a national admin with national Tour EOI read
          and tour management permissions.
        </p>
        <Link href="/tour-eoi">Back to Tour EOIs</Link>
      </section>
    );
  return children;
}

export function TourSetup() {
  return (
    <AllocationAccess>
      <AllocationHome />
    </AllocationAccess>
  );
}

function AllocationHome() {
  const started = useStartedTourAllocations();
  const [open, setOpen] = useState(false);
  const plans = started.data;
  const empty = !started.isError && plans?.length === 0;
  return (
    <div className="page page-wide">
      <div className={styles.setup}>
        <Link className="muted" href="/tour-eoi">
          ← Tour EOIs
        </Link>
        <header>
          <h1 className="title">Tour seva allocation</h1>
          <p className="subtitle">
            Continue an allocation or choose a tour to start planning seva.
          </p>
        </header>
        <section
          aria-labelledby="started-title"
          className={`card card-pad ${styles.started}`}
        >
          <h2 id="started-title">Allocations in progress</h2>
          {started.isError ? (
            <div role="alert">
              <p>
                {plans?.length
                  ? "Could not refresh allocations. Showing the last available list."
                  : "Could not load allocations in progress."}
              </p>
              <button
                type="button"
                className="btn btn-outline btn-sm"
                onClick={() => void started.refetch()}
              >
                Retry
              </button>
            </div>
          ) : !plans ? (
            <p role="status">Loading allocations…</p>
          ) : empty ? (
            <p>
              No allocations in progress. Choose a host tour and event below to
              get started.
            </p>
          ) : null}
          {!!plans?.length && (
            <>
              <p>Most recently updated first.</p>
              <ul className={styles.plans}>
                {plans.map((plan, index) => (
                  <li key={`${plan.host}/${plan.event_id}`}>
                    <div>
                      <span className={styles.eyebrow}>
                        {tourHosts[plan.host].name}
                      </span>
                      <h3>{plan.event_name}</h3>
                      <p>
                        {plan.area_count}{" "}
                        {plan.area_count === 1 ? "seva area" : "seva areas"} ·{" "}
                        {plan.placement_count}{" "}
                        {plan.placement_count === 1
                          ? "placement"
                          : "placements"}
                      </p>
                    </div>
                    <Link
                      href={eventPath(plan.host, plan.event_id)}
                      className={`btn ${index === 0 ? "btn-primary" : "btn-outline"}`}
                      aria-label={`Continue allocation for ${plan.event_name} (${tourHosts[plan.host].name})`}
                    >
                      Continue allocation <span aria-hidden="true">→</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
        {!empty && (
          <button
            type="button"
            className={`btn btn-outline ${styles.chooseButton}`}
            aria-expanded={open}
            aria-controls="allocation-chooser"
            onClick={() => setOpen((value) => !value)}
          >
            {plans?.length
              ? "Start another allocation"
              : "Choose a tour manually"}
          </button>
        )}
        <div id="allocation-chooser" hidden={!empty && !open}>
          {(empty || open) && <ChooseTour />}
        </div>
      </div>
    </div>
  );
}

function ChooseTour() {
  const router = useRouter();
  const [host, setHost] = useState<TourHost | "">("");
  const [eventId, setEventId] = useState("");
  const [showGuestMatching, setShowGuestMatching] = useState(false);
  const setup = useTourAllocationSetup(host);
  const events = setup.data?.events ?? [];
  const event = events.find((e) => e.id === eventId);
  const ready = !!(host && event && !setup.isError);
  return (
    <div className={styles.chooser}>
      <form
        className={`card card-pad ${styles.form}`}
        onSubmit={(e) => {
          e.preventDefault();
          if (ready && host) router.push(eventPath(host, eventId));
        }}
      >
        <h2>Choose a tour</h2>
        <Field label="Host tour">
          <select
            style={inputStyle}
            value={host}
            onChange={(e) => {
              setHost(e.target.value as TourHost | "");
              setEventId("");
              setShowGuestMatching(false);
            }}
          >
            <option value="">Choose a host tour</option>
            {Object.entries(tourHosts).map(([slug, h]) => (
              <option key={slug} value={slug}>
                {h.name}
              </option>
            ))}
          </select>
        </Field>
        {host && (
          <p className={styles.hint}>EOIs from: {tourHosts[host].sources}.</p>
        )}
        <Field label="Master Tour event">
          <select
            style={inputStyle}
            value={eventId}
            disabled={!host || !events.length || setup.isError}
            onChange={(e) => setEventId(e.target.value)}
          >
            <option value="">
              {!host
                ? "Choose a host tour first"
                : setup.isLoading
                  ? "Loading events…"
                  : "Choose a Master Tour event"}
            </option>
            {events.map((e) => (
              <option key={e.id} value={e.id}>
                {e.name}
                {e.archived ? " (archived)" : ""}
              </option>
            ))}
          </select>
        </Field>
        {host && setup.isError ? (
          <p role="alert">
            Could not load events for {tourHosts[host].name}.{" "}
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => void setup.refetch()}
            >
              Retry
            </button>
          </p>
        ) : host && setup.data && !events.length ? (
          <p role="status">
            No Master Tour events are set up for {tourHosts[host].name}.
          </p>
        ) : null}
        {event?.archived && (
          <p className={styles.hint}>
            Archived event. You can review placements but cannot change them.
          </p>
        )}
        <footer className={styles.footer}>
          <button type="submit" className="btn btn-primary" disabled={!ready}>
            Next <span aria-hidden="true">→</span>
          </button>
        </footer>
      </form>
      {host && (
        <div>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            aria-expanded={showGuestMatching}
            aria-controls="guest-matching"
            onClick={() => setShowGuestMatching((open) => !open)}
          >
            Match guest records (optional)
          </button>
          <div id="guest-matching" hidden={!showGuestMatching}>
            {showGuestMatching && (
              <GuestReconciliation key={host} host={host} />
            )}
          </div>
        </div>
      )}
    </div>
  );
}

type EventProps = { host: TourHost; eventId: string };
export function TourEventWorkspace({ host, eventId }: EventProps) {
  return (
    <AllocationAccess>
      <PeopleBoard key={host + "/" + eventId} host={host} eventId={eventId} />
    </AllocationAccess>
  );
}

function PeopleBoard({ host, eventId }: EventProps) {
  const query = useTourAllocation(host, eventId);
  const { can, canInCentre } = useCurrentUser();
  const data = query.data;
  const event = data?.events.find((e) => e.id === eventId);
  const back = (
    <Link href={setupPath} className="btn btn-outline">
      Back to allocations
    </Link>
  );
  if (query.isError || (data && (!event || data.event_id !== eventId)))
    return (
      <section className="page">
        <h1 className="title">Allocation unavailable</h1>
        <p role="alert">
          Could not open this Master Tour event for {tourHosts[host].name}.
        </p>
        <div className={styles.links}>
          {back}
          <button
            className="btn btn-ghost"
            onClick={() => void query.refetch()}
          >
            Retry
          </button>
        </div>
      </section>
    );
  if (!data || !event)
    return (
      <p className="page" role="status">
        Loading {tourHosts[host].name} allocation…
      </p>
    );
  const missing = expectedSources[host].filter(
    (slug) => !data.configured_sources.includes(slug),
  );
  return (
    <div className="page page-wide field-sheet field-sheet-list">
      <header className={styles.boardHead}>
        <div>
          <p className={styles.eyebrow}>{tourHosts[host].name} allocation</p>
          <h1 className="title">{event.name}</h1>
        </div>
        {back}
      </header>
      {event.archived && (
        <p role="note">Archived event: placements are read-only.</p>
      )}
      <AllocationRoster
        canOpenProfile={(centreId) => !!canInCentre?.("sevadar.read", centreId)}
        host={host}
        data={data}
        canPlanDemand={can("seva_demand.read")}
      />
      <details className={`card card-pad ${styles.details}`}>
        <summary>
          EOI feed details
          {missing.length || !data.guest_feed_enabled
            ? " · check coverage"
            : ""}
        </summary>
        <p>
          <b>Configured EOI sources:</b>{" "}
          {data.configured_sources.join(", ") || "None"}
        </p>
        {missing.length > 0 && (
          <p role="note">
            Coverage is incomplete. Missing source configuration:{" "}
            {missing.join(", ")}.
          </p>
        )}
        {!data.guest_feed_enabled && (
          <p role="note">
            Guest sync is off. New guest EOIs will not appear for allocation.
          </p>
        )}
      </details>
    </div>
  );
}
