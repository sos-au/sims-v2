"use client";

import * as React from "react";
import type { IdCardRead } from "@/lib/api-types";
import { LIVE_ID_CARD_STATUSES } from "@/lib/id-card-labels";

export function isLiveCard(card: IdCardRead): boolean {
  return LIVE_ID_CARD_STATUSES.includes(card.status);
}

function sameFacts(a: IdCardRead, b: IdCardRead): boolean {
  return (
    a.status === b.status &&
    a.download_format === b.download_format &&
    a.printed_before === b.printed_before &&
    a.photo_url === b.photo_url
  );
}

function droppedNotice(count: number): string {
  return count === 1
    ? "1 selected card is no longer current and was removed from the selection."
    : `${count} selected cards are no longer current and were removed from the selection.`;
}

type Rows = ReadonlyMap<string, IdCardRead>;

/**
 * Cards chosen on any page. Whole rows are kept, so the Mark printed
 * questions can check cards that are not on the page being shown.
 */
export function useCardSelection() {
  const [rows, setRows] = React.useState<Rows>(() => new Map());
  const [placeholderIds, setPlaceholderIds] = React.useState<
    ReadonlySet<string>
  >(() => new Set());
  const [placeholderReason, setPlaceholderReason] = React.useState("");
  const [notice, setNotice] = React.useState<string | null>(null);

  const drop = React.useCallback((ids: string[]) => {
    setPlaceholderIds((previous) => {
      const next = new Set(previous);
      ids.forEach((id) => next.delete(id));
      return next.size === previous.size ? previous : next;
    });
  }, []);

  const toggle = React.useCallback(
    (card: IdCardRead) => {
      setRows((previous) => {
        const next = new Map(previous);
        if (!next.delete(card.id)) next.set(card.id, card);
        return next;
      });
      drop([card.id]);
    },
    [drop],
  );

  const togglePage = React.useCallback(
    (page: IdCardRead[]) => {
      const live = page.filter(isLiveCard);
      setRows((previous) => {
        const next = new Map(previous);
        const allOn = live.length > 0 && live.every((c) => next.has(c.id));
        for (const card of live) {
          if (allOn) next.delete(card.id);
          else next.set(card.id, card);
        }
        if (allOn) drop(live.map((card) => card.id));
        return next;
      });
    },
    [drop],
  );

  function togglePlaceholder(card: IdCardRead) {
    const turnOn = !placeholderIds.has(card.id);
    setPlaceholderIds((previous) => {
      const next = new Set(previous);
      if (turnOn) next.add(card.id);
      else next.delete(card.id);
      return next;
    });
    if (turnOn) {
      setRows((previous) =>
        previous.has(card.id) ? previous : new Map(previous).set(card.id, card),
      );
    }
  }

  const refresh = React.useCallback(
    (fresh: IdCardRead[]) => {
      const gone = fresh.filter((c) => rows.has(c.id) && !isLiveCard(c));
      const changed = fresh.filter((c) => {
        const old = rows.get(c.id);
        return old && isLiveCard(c) && !sameFacts(old, c);
      });
      if (gone.length === 0 && changed.length === 0) return;
      setRows((previous) => {
        const next = new Map(previous);
        gone.forEach((c) => next.delete(c.id));
        changed.forEach((c) => next.set(c.id, c));
        return next;
      });
      if (gone.length === 0) return;
      drop(gone.map((c) => c.id));
      setNotice(droppedNotice(gone.length));
    },
    [rows, drop],
  );

  const clear = React.useCallback(() => {
    setRows(new Map());
    setPlaceholderIds(new Set());
    setPlaceholderReason("");
    setNotice(null);
  }, []);

  return {
    cards: Array.from(rows.values()),
    has: (id: string) => rows.has(id),
    placeholderIds,
    placeholderReason,
    setPlaceholderReason,
    notice,
    dismissNotice: () => setNotice(null),
    toggle,
    togglePage,
    togglePlaceholder,
    refresh,
    clear,
  };
}

export type CardSelection = ReturnType<typeof useCardSelection>;
