"use client";

import * as React from "react";

/**
 * The newest data, or the last good data while a query has none: after the slot
 * size changes, or when the page moves from one count request to the other. The
 * figures must not blank while the next reply is on its way.
 */
export function useLastGood<T>(data: T | undefined): T | null {
  const [last, setLast] = React.useState<T | null>(data ?? null);
  if (data !== undefined && data !== last) setLast(data);
  return data ?? last;
}
