"use client";

import * as React from "react";

/**
 * Keeps the selected tab in view in a tab list that scrolls sideways, as the
 * profile tabs do on a phone. `active` is null while the list is not shown.
 */
export function useActiveTabInView(
  listRef: React.RefObject<HTMLElement | null>,
  active: string | null,
) {
  React.useEffect(() => {
    if (active === null) return;
    const tab = listRef.current?.querySelector<HTMLElement>(
      '[role="tab"][aria-selected="true"]',
    );
    // "nearest" leaves a tab that already shows where it is, so the page does not jump.
    tab?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [listRef, active]);
}
