"use client";

import * as React from "react";
import Link from "next/link";
import { isAxiosError } from "axios";
import { Icon } from "@/components/icon";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { useImportCan } from "@/lib/hooks/use-import-can";
import { landingPath } from "@/lib/landing-path";
import {
  useTodaysCount,
  useTodaysCountBreakdown,
  type SlotMinutes,
  type TodaysCount,
} from "@/lib/todays-count-api";
import { TodaysCountBreakdown } from "./todays-count-breakdown";
import { centreClock } from "./todays-count-format";
import { useLastGood } from "./use-last-good";

const BREAKDOWN = "todays_count.breakdown";

export const SETUP_TEXT =
  "Today's count is not available: this database's centre is not set. Ask the system administrator to set it.";

/** The always-open count page (Decision 042). */
export function TodaysCountView({ hasSession }: { hasSession: boolean }) {
  return (
    <main className="todays-count field-sheet">
      <h1 className="sr-only">Today&apos;s count</h1>
      {hasSession ? <SignedInCount /> : <OpenCount />}
    </main>
  );
}

function OpenCount() {
  const query = useTodaysCount();
  return <Tally data={query.data} error={query.error} />;
}

// Only a new sign-in or a role change ends a 401 or 403, and the page keeps
// the signed-in user after one, so asking again could never succeed.
function accessLost(error: unknown) {
  if (!isAxiosError(error)) return false;
  const status = error.response?.status;
  return status === 401 || status === 403;
}

/**
 * A breakdown holder makes one request: its reply carries the two numbers, so
 * the cards and the table always match. Everyone else makes the open request,
 * and so does a holder whose sign-in or permission has ended.
 */
function SignedInCount() {
  const { user, isError } = useCurrentUser();
  const canImport = useImportCan();
  const [slotMinutes, setSlotMinutes] = React.useState<SlotMinutes>(30);
  const [lost, setLost] = React.useState(false);
  const holder = !lost && canImport(BREAKDOWN);
  const breakdown = useTodaysCountBreakdown(slotMinutes, holder);
  // Waiting for the user keeps a holder from making the open request as well.
  const open = useTodaysCount(!holder && (Boolean(user) || isError));

  if (!lost && accessLost(breakdown.error)) setLost(true);
  const query = holder ? breakdown : open;

  return (
    <>
      <BackToSims />
      <Tally data={query.data} error={query.error} />
      {holder ? (
        <TodaysCountBreakdown
          data={breakdown.data}
          failed={breakdown.isError}
          slotMinutes={slotMinutes}
          onSlotMinutes={setSlotMinutes}
        />
      ) : null}
    </>
  );
}

function Tally({
  data,
  error,
}: {
  data: TodaysCount | undefined;
  error: unknown;
}) {
  const counts = useLastGood(data);
  const failed = error !== null && error !== undefined;

  if (isAxiosError(error) && error.response?.status === 409) {
    return (
      <p className="todays-count-notice" role="alert">
        {SETUP_TEXT}
      </p>
    );
  }
  if (!counts) {
    return (
      <p className="todays-count-notice" role="status">
        {failed
          ? "Could not load today's count. Trying again."
          : "Loading today's count…"}
      </p>
    );
  }
  return <TallyBoard counts={counts} failed={failed} />;
}

function TallyBoard({
  counts,
  failed,
}: {
  counts: TodaysCount;
  failed: boolean;
}) {
  const time = centreClock(counts.as_of);
  return (
    <section className="todays-count-board" aria-label="Today's count">
      <div className="todays-count-tallies">
        <TallyFigure label="On site now" value={counts.on_site_now} />
        <TallyFigure label="Checked in today" value={counts.checked_in_today} />
      </div>
      <p
        className="todays-count-updated"
        data-failed={failed ? "true" : undefined}
      >
        {failed ? `Last updated ${time}. Trying again.` : `Updated ${time}`}
      </p>
    </section>
  );
}

function TallyFigure({ label, value }: { label: string; value: number }) {
  const id = React.useId();
  return (
    <div className="todays-count-tally" role="group" aria-labelledby={id}>
      <p className="todays-count-label" id={id}>
        {label}
      </p>
      {/* Keyed on the value so a change replays the settle-in once. */}
      <p className="todays-count-figure" key={value}>
        {value.toLocaleString("en-AU")}
      </p>
    </div>
  );
}

function BackToSims() {
  const { user, can, isQrOnly, isTourOnly } = useCurrentUser();
  const canImport = useImportCan();
  if (!user) return null;
  const landing = isTourOnly
    ? "/tour-eoi"
    : landingPath(can, isQrOnly, canImport);
  // A breakdown-only user lands here; Settings is their way to sign out.
  const href = landing === "/todays_count" ? "/settings" : landing;
  return (
    <nav className="todays-count-nav" aria-label="SIMS">
      <Link className="btn btn-ghost" href={href}>
        <Icon name="chevLeft" aria-hidden="true" />
        Back to SIMS
      </Link>
    </nav>
  );
}
