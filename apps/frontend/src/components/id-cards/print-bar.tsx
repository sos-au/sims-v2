"use client";

import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { GuardedActions, type GuardedAction } from "./guarded-actions";
import { PlaceholderReasonField } from "./placeholder-photo-picker";
import type { CardSelection } from "./use-card-selection";
import { printRequest, useCardPrint, type PrintFormat } from "./use-card-print";

const NOTHING_SELECTED = "no cards are selected. Select one or more cards";

function countText(count: number): string {
  if (count === 0) return "Choose cards below to print or mark as printed.";
  return count === 1 ? "1 card selected" : `${count} cards selected`;
}

type Props = {
  centreId: string | null;
  selection: CardSelection;
  canPdf: boolean;
  canBadgy: boolean;
  canMark: boolean;
  onMarkPrinted: () => void;
};

function blockedFor(
  task: string,
  count: number,
  needsReason: boolean,
): string | null {
  if (count === 0)
    return `${task} cannot be started because ${NOTHING_SELECTED}, then try again.`;
  if (!needsReason) return null;
  return `${task} cannot be started because placeholder photos need a reason. Type the reason, then try again.`;
}

export function PrintBar({
  centreId,
  selection,
  canPdf,
  canBadgy,
  canMark,
  onMarkPrinted,
}: Props) {
  const { cards, placeholderIds, placeholderReason } = selection;
  const printing = useCardPrint(selection.clear);
  const count = cards.length;
  const placeholders = cards.filter((c) => placeholderIds.has(c.id)).length;
  const needsReason = placeholders > 0 && !placeholderReason.trim();

  function start(format: PrintFormat) {
    if (!centreId) return;
    void printing.print(
      format,
      printRequest(centreId, cards, placeholderIds, placeholderReason),
    );
  }

  const actions: GuardedAction[] = [];
  if (canPdf) {
    actions.push({
      key: "pdf",
      label: "PDF",
      blockedReason: blockedFor("Print as PDF", count, needsReason),
      onAction: () => start("pdf"),
    });
  }
  if (canBadgy) {
    actions.push({
      key: "badgy",
      label: "Badgy",
      blockedReason: blockedFor("Print for Badgy", count, needsReason),
      onAction: () => start("badgy"),
    });
  }
  if (canMark) {
    actions.push({
      key: "mark",
      label: "Mark printed",
      blockedReason: blockedFor("Mark printed", count, false),
      onAction: onMarkPrinted,
    });
  }
  actions.push({
    key: "clear",
    label: "Clear selection",
    blockedReason: count === 0 ? "There is no selection to clear." : null,
    onAction: selection.clear,
  });

  return (
    <section className="card card-pad id-card-print-bar" aria-label="Print">
      <p className="id-card-print-bar__count" aria-live="polite">
        {countText(count)}
      </p>
      <GuardedActions actions={actions} />
      {placeholders > 0 && (
        <PlaceholderReasonField
          value={placeholderReason}
          onChange={selection.setPlaceholderReason}
        />
      )}
      {printing.message && (
        <InlineFeedback variant="error" description={printing.message} />
      )}
      {printing.password && (
        <InlineFeedback
          variant="info"
          description={`The Badgy package password is ${printing.password}. Keep it to open the package.`}
        />
      )}
    </section>
  );
}
