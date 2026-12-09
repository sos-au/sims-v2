"use client";

import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import type { ReactNode } from "react";
import { useTourHosts } from "@/lib/tour-allocation-api";
import type { TourHost } from "@/lib/tour-allocation";

/** Host-specific reports and rosters require confirmation from the backend. */
export function TourHostAccess({
  accessKey,
  defaultReport,
  children,
}: {
  accessKey: string;
  /** A mixed-role user's default report enforces its own independent scope. */
  defaultReport?: ReactNode;
  children: (hosts: TourHost[]) => ReactNode;
}) {
  const query = useTourHosts(accessKey);
  if (query.isError)
    return (
      <>
        <section className="page" role="alert">
          <p>Could not load your tour hosts.</p>
          <SimsActionButton
            type="button"
            className="btn btn-outline"
            onClick={() => void query.refetch()}
          >
            Retry
          </SimsActionButton>
        </section>
        {defaultReport}
      </>
    );
  if (!query.data)
    return (
      <p className="page" role="status">
        Loading your tour hosts…
      </p>
    );
  if (!query.data.length)
    return (
      defaultReport ?? (
        <p className="page" role="status">
          No active tour hosts are assigned to you. Contact your administrator
          to request access.
        </p>
      )
    );
  return children(query.data);
}
