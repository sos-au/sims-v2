"use client";

import type { ReactNode } from "react";
import { useTourHosts } from "@/lib/tour-allocation-api";
import type { TourHost } from "@/lib/tour-allocation";

/** Do not mount a report or roster until the backend confirms the user's hosts. */
export function TourHostAccess({
  accessKey,
  children,
}: {
  accessKey: string;
  children: (hosts: TourHost[]) => ReactNode;
}) {
  const query = useTourHosts(accessKey);
  if (query.isError)
    return (
      <section className="page" role="alert">
        <p>Could not load your tour hosts.</p>
        <button
          type="button"
          className="btn btn-outline"
          onClick={() => void query.refetch()}
        >
          Retry
        </button>
      </section>
    );
  if (!query.data)
    return (
      <p className="page" role="status">
        Loading your tour hosts…
      </p>
    );
  if (!query.data.length)
    return (
      <p className="page" role="status">
        No active tour hosts are assigned to you. Contact your administrator to
        request access.
      </p>
    );
  return children(query.data);
}
