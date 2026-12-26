"use client";

import {
  ActionButton as SimsActionButton,
  FormSurface as SimsFormSurface,
  SectionSurface as SimsSectionSurface,
} from "@/components/ui/material-controls";
import { useState, type ReactNode } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Field, inputStyle } from "@/components/primitives";
import { TourHostAccess } from "@/components/tour-host-access";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  tourHosts,
  mayAllocateTour,
  isNationalTourPlanner,
  tourAccessKey,
  type TourHost,
} from "@/lib/tour-allocation";
import {
  type AllocationAttendanceWindow,
  useStartedTourAllocations,
  useTourAllocation,
  useTourAllocationSetup,
} from "@/lib/tour-allocation-api";
import { AllocationRoster } from "./roster";
import { ContactImportPanel } from "./contact-import";
import { GuestReconciliation } from "./guests";
import styles from "./flow.module.css";

const setupPath = "/tour-eoi/allocation";
const eventPath = (host: TourHost, eventId: string) =>
  `${setupPath}/${host}/${encodeURIComponent(eventId)}`;

function AllocationAccess({
  host,
  children,
}: {
  host?: TourHost;
  children: (
    hosts: TourHost[],
    canManageIdentities: boolean,
    accessKey: string,
  ) => ReactNode;
}) {
  const { user, isLoading } = useCurrentUser();
  if (isLoading) return <p role="status">Checking allocation access…</p>;
  if (!user || !mayAllocateTour(user))
    return (
      <section className="page">
        <h1 className="title">No allocation access</h1>
        <p>You need tour allocation access for an assigned host.</p>
        <Link href="/tour-eoi">Back to Tour EOIs</Link>
      </section>
    );
  const accessKey = tourAccessKey(user);
  return (
    <TourHostAccess accessKey={accessKey}>
      {(hosts) =>
        host && !hosts.includes(host) ? (
          <section className="page">
            <h1 className="title">No allocation access</h1>
            <p>This host is outside your assigned tours.</p>
            <Link href={setupPath}>Back to allocations</Link>
          </section>
        ) : (
          children(hosts, isNationalTourPlanner(user), accessKey)
        )
      }
    </TourHostAccess>
  );
}

export function TourSetup() {
  return (
    <AllocationAccess>
      {(hosts, canManageIdentities, accessKey) => (
        <AllocationHome
          key={accessKey}
          hosts={hosts}
          canManageIdentities={canManageIdentities}
          accessKey={accessKey}
        />
      )}
    </AllocationAccess>
  );
}

type HostOptions = { hosts: TourHost[]; canManageIdentities: boolean };
function AllocationHome({
  hosts,
  canManageIdentities,
  accessKey,
}: HostOptions & { accessKey: string }) {
  const started = useStartedTourAllocations(accessKey);
  const [open, setOpen] = useState(false);
  const plans = started.data?.filter((plan) => hosts.includes(plan.host));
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
        <SimsSectionSurface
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
              <SimsActionButton
                type="button"
                className="btn btn-outline btn-sm"
                onClick={() => void started.refetch()}
              >
                Retry
              </SimsActionButton>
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
                          ? "allocation"
                          : "allocations"}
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
        </SimsSectionSurface>
        {!empty && (
          <SimsActionButton
            type="button"
            className={`btn btn-outline ${styles.chooseButton}`}
            aria-expanded={open}
            aria-controls="allocation-chooser"
            onClick={() => setOpen((value) => !value)}
          >
            {plans?.length
              ? "Start another allocation"
              : "Choose a tour manually"}
          </SimsActionButton>
        )}
        <div id="allocation-chooser" hidden={!empty && !open}>
          {(empty || open) && (
            <ChooseTour
              key={hosts.join(",")}
              hosts={hosts}
              canManageIdentities={canManageIdentities}
            />
          )}
        </div>
      </div>
    </div>
  );
}

function ChooseTour({ hosts, canManageIdentities }: HostOptions) {
  const router = useRouter();
  const [host, setHost] = useState<TourHost | "">(
    hosts.length === 1 ? hosts[0] : "",
  );
  const [eventId, setEventId] = useState("");
  const [showGuestMatching, setShowGuestMatching] = useState(false);
  const setup = useTourAllocationSetup(host);
  const events = setup.data?.events ?? [];
  const event = events.find((e) => e.id === eventId);
  const ready = !!(host && event && !setup.isError);
  return (
    <div className={styles.chooser}>
      <SimsFormSurface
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
            {hosts.map((slug) => (
              <option key={slug} value={slug}>
                {tourHosts[slug].name}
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
            <SimsActionButton
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => void setup.refetch()}
            >
              Retry
            </SimsActionButton>
          </p>
        ) : host && setup.data && !events.length ? (
          <p role="status">
            No Master Tour events are set up for {tourHosts[host].name}.
          </p>
        ) : null}
        {event?.archived && (
          <p className={styles.hint}>
            Archived event. You can review allocations but cannot change them.
          </p>
        )}
        <footer className={styles.footer}>
          <SimsActionButton
            type="submit"
            className="btn btn-primary"
            disabled={!ready}
          >
            Next <span aria-hidden="true">→</span>
          </SimsActionButton>
        </footer>
      </SimsFormSurface>
      {canManageIdentities && host && setup.data && !setup.isError && (
        <ContactImportPanel
          key={host}
          host={host}
          sources={setup.data.configured_sources}
        />
      )}
      {canManageIdentities && host && (
        <div>
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            aria-expanded={showGuestMatching}
            aria-controls="guest-matching"
            onClick={() => setShowGuestMatching((open) => !open)}
          >
            Match guest records (optional)
          </SimsActionButton>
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
    <AllocationAccess host={host}>
      {(_hosts, canManageIdentities, accessKey) => (
        <PeopleBoard
          key={accessKey + host + "/" + eventId}
          host={host}
          eventId={eventId}
          canManageIdentities={canManageIdentities}
          accessKey={accessKey}
        />
      )}
    </AllocationAccess>
  );
}

function PeopleBoard({
  host,
  eventId,
  canManageIdentities,
  accessKey,
}: EventProps & { canManageIdentities: boolean; accessKey: string }) {
  const [attendanceWindow, setAttendanceWindow] =
    useState<AllocationAttendanceWindow>({ period: "12m" });
  const query = useTourAllocation(host, eventId, accessKey, attendanceWindow);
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
          {query.isError && attendanceWindow.period !== "12m" && (
            <SimsActionButton
              className="btn btn-outline"
              onClick={() => setAttendanceWindow({ period: "12m" })}
            >
              Reset attendance period
            </SimsActionButton>
          )}
          <SimsActionButton
            className="btn btn-ghost"
            onClick={() => void query.refetch()}
          >
            Retry
          </SimsActionButton>
        </div>
      </section>
    );
  if (!data || !event)
    return (
      <p className="page" role="status">
        Loading {tourHosts[host].name} allocation…
      </p>
    );
  return (
    <div className="page page-wide">
      <header className={styles.boardHead}>
        <div>
          <p className={styles.eyebrow}>{tourHosts[host].name} allocation</p>
          <h1 className="title">{event.name}</h1>
        </div>
        {back}
      </header>
      {event.archived && (
        <p role="note">Archived event: allocations are read-only.</p>
      )}
      <AllocationRoster
        attendanceWindow={attendanceWindow}
        changeAttendanceWindow={setAttendanceWindow}
        attendancePending={query.isPlaceholderData}
        accessKey={accessKey}
        canManageIdentities={canManageIdentities}
        rosterTools={
          canManageIdentities &&
          !event.archived && (
            <ContactImportPanel host={host} sources={data.configured_sources} />
          )
        }
        canOpenProfile={(centreId) => !!canInCentre?.("sevadar.read", centreId)}
        host={host}
        data={data}
        canPlanDemand={can("seva_demand.read")}
      />
    </div>
  );
}
