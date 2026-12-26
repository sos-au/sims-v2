"use client";

import { SectionSurface as SimsSectionSurface } from "@/components/ui/material-controls";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { GuardedActions, type GuardedAction } from "./guarded-actions";
import { PlaceholderReasonField } from "./placeholder-photo-picker";
import type { CardSelection } from "./use-card-selection";
import { printRequest, useCardPrint, type PrintFormat } from "./use-card-print";

export type BarDialog = "mark" | "given" | "revoke" | "comment";

const NOTHING_SELECTED = "no cards are selected. Select one or more cards";
const NO_CENTRE =
  "no single centre is chosen. Choose a centre at the top of the page";
const DOWNLOADING = "Downloading the cards. Wait for the download to finish.";

function countText(count: number): string {
  if (count === 0) return "Choose cards below to print or change them.";
  return count === 1 ? "1 card selected" : `${count} cards selected`;
}

type Props = {
  centreId: string | null;
  selection: CardSelection;
  canPdf: boolean;
  canBadgy: boolean;
  canMark: boolean;
  canRevoke: boolean;
  canComment: boolean;
  onOpen: (dialog: BarDialog) => void;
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
  canRevoke,
  canComment,
  onOpen,
}: Props) {
  const { cards, placeholderIds, placeholderReason } = selection;
  const printing = useCardPrint(selection.clear);
  const count = cards.length;
  const placeholders = cards.filter((c) => placeholderIds.has(c.id)).length;
  const needsReason = placeholders > 0 && !placeholderReason.trim();

  function start(format: PrintFormat) {
    if (!centreId || printing.busy) return;
    void printing.print(
      format,
      printRequest(centreId, cards, placeholderIds, placeholderReason),
    );
  }

  function printAction(
    key: PrintFormat,
    label: string,
    task: string,
  ): GuardedAction {
    return {
      key,
      label,
      group: "Print",
      busy: printing.busy,
      blockedReason: printing.busy
        ? DOWNLOADING
        : centreId
          ? blockedFor(task, count, needsReason)
          : `${task} cannot be started because ${NO_CENTRE}, then try again.`,
      onAction: () => start(key),
    };
  }

  function barAction(
    key: BarDialog,
    label: string,
    task: string,
  ): GuardedAction {
    return {
      key,
      label,
      group: "Change status",
      tone: key === "revoke" ? "danger" : undefined,
      blockedReason: blockedFor(task, count, false),
      onAction: () => onOpen(key),
    };
  }

  const actions: GuardedAction[] = [];
  if (canPdf) actions.push(printAction("pdf", "Print as PDF", "Print as PDF"));
  if (canBadgy)
    actions.push(printAction("badgy", "Print for Badgy", "Print for Badgy"));
  if (canMark) {
    actions.push(barAction("mark", "Mark printed", "Mark printed"));
    actions.push(barAction("given", "Given to sevadar", "Given to sevadar"));
  }
  if (canRevoke)
    actions.push(barAction("revoke", "Revoke card", "Revoke card"));
  if (canComment) {
    actions.push({
      key: "comment",
      label: "Add comment",
      group: "Notes",
      blockedReason: blockedFor("Add comment", count, false),
      onAction: () => onOpen("comment"),
    });
  }
  actions.push({
    key: "clear",
    label: "Clear selection",
    group: "Selection",
    blockedReason: count === 0 ? "There is no selection to clear." : null,
    onAction: selection.clear,
  });

  return (
    <SimsSectionSurface
      className="card card-pad id-card-print-bar"
      aria-label="Selected cards"
    >
      <p className="id-card-print-bar__count" aria-live="polite">
        {countText(count)}
      </p>
      <GuardedActions actions={actions} />
      {selection.notice && (
        <InlineFeedback
          variant="warning"
          description={selection.notice}
          onDismiss={selection.dismissNotice}
        />
      )}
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
    </SimsSectionSurface>
  );
}
