"use client";

import { useState } from "react";
import Link from "next/link";
import { Field, inputStyle } from "@/components/primitives";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  tourHosts,
  mayAllocateTour,
  expectedSources,
  type TourHost,
} from "@/lib/tour-allocation";
import { useTourAllocation } from "@/lib/tour-allocation-api";
import { AllocationRoster } from "./roster";
import { GuestReconciliation } from "./guests";
import styles from "./workspace.module.css";

export default function TourAllocationPage() {
  const { user, isLoading } = useCurrentUser();
  const [host, setHost] = useState<TourHost>("melbourne");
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
  return (
    <div className="page page-wide field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <Link className="muted" href="/tour-eoi">
            ← Tour EOIs
          </Link>
          <h1 className="title">Tour seva allocation</h1>
          <p className="subtitle">
            Draft placements directly from submitted EOIs. A SIMS match adds
            local history but is not required. These plans do not change ongoing
            seva assignments.
          </p>
        </div>
      </div>
      <div className="card card-pad">
        <div className={styles.controls}>
          <Field label="Host tour">
            <select
              style={inputStyle}
              value={host}
              onChange={(e) => setHost(e.target.value as TourHost)}
            >
              {Object.entries(tourHosts).map(([slug, option]) => (
                <option key={slug} value={slug}>
                  {option.name}
                </option>
              ))}
            </select>
          </Field>
          <div>
            <b>Contributing centres</b>
            <p className="muted">{tourHosts[host].sources}</p>
          </div>
        </div>
      </div>
      <HostWorkspace key={host} host={host} />
      <GuestReconciliation key={`guests-${host}`} host={host} />
    </div>
  );
}

function HostWorkspace({ host }: { host: TourHost }) {
  const [eventId, setEventId] = useState("");
  const query = useTourAllocation(host, eventId);
  const { can } = useCurrentUser();
  if (query.isError)
    return (
      <div role="alert" className="card card-pad">
        Could not load the {tourHosts[host].name} allocation workspace.{" "}
        <button className="btn btn-ghost" onClick={() => void query.refetch()}>
          Retry
        </button>
      </div>
    );
  const data = query.data;
  if (!data)
    return <p role="status">Loading {tourHosts[host].name} allocation…</p>;
  const missing = expectedSources[host].filter(
    (slug) => !data.configured_sources.includes(slug),
  );
  return (
    <>
      <div className="card card-pad">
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
            Guest sync is off. New guest EOIs will not appear for allocation or
            reconciliation.
          </p>
        )}
        <Field label="Master Tour event">
          <select
            style={inputStyle}
            value={data.event_id ?? ""}
            onChange={(e) => setEventId(e.target.value)}
            disabled={!data.events.length}
          >
            <option value="" disabled>
              Choose a Master Tour event
            </option>
            {data.events.map((event) => (
              <option key={event.id} value={event.id}>
                {event.name}
                {event.archived ? " (archived)" : ""}
              </option>
            ))}
          </select>
        </Field>
        {!data.events.length ? (
          <p className="muted">
            No eligible Master Tour event for {tourHosts[host].name}. Set up the
            host event before assigning seva.
          </p>
        ) : !data.event_id ? (
          <p className="muted">
            Choose an event to view its planned places and start allocating.
          </p>
        ) : null}
        {data.events.some((e) => e.id === data.event_id && e.archived) && (
          <p role="note">Archived event: placements are read-only.</p>
        )}
      </div>
      <AllocationRoster
        key={data.event_id ?? "no-event"}
        host={host}
        data={data}
        canPlanDemand={can("seva_demand.read")}
      />
    </>
  );
}
