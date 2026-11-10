"use client";

import * as React from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { IdCardRead, PaperPrintRequest } from "@/lib/api-types";
import { feedback } from "@/lib/feedback";
import {
  downloadBadgyPackage,
  downloadPaperPrintPdf,
} from "@/lib/id-cards-api";
import { queryKeys } from "@/lib/query-keys";
import { withTotpStepUp } from "@/lib/with-totp-step-up";
import { useDialogSubmit } from "./use-dialog-submit";

export type PrintFormat = "pdf" | "badgy";

type Meta = { itemCount: number; packagePassword?: string };

export function printRequest(
  centreId: string,
  cards: IdCardRead[],
  placeholderIds: ReadonlySet<string>,
  reason: string,
): PaperPrintRequest {
  const placeholders = cards.filter((card) => placeholderIds.has(card.id));
  return {
    centre_id: centreId,
    sevadar_ids: cards.map((card) => card.sevadar_id),
    require_photo: true,
    ...(placeholders.length > 0
      ? {
          placeholder_sevadar_ids: placeholders.map((c) => c.sevadar_id),
          placeholder_reason: reason.trim(),
        }
      : {}),
  };
}

function doneText(format: PrintFormat, count: number): string {
  const cards = count === 1 ? "1 card is" : `${count} cards are`;
  return `${cards} downloaded as ${format === "pdf" ? "a PDF" : "a Badgy package"}.`;
}

/** Runs one print download. The server's refusal text is shown as sent. */
export function useCardPrint(onPrinted: () => void) {
  const queryClient = useQueryClient();
  const { message, submitting, run } = useDialogSubmit(
    "Printing cannot be completed because the server did not answer. Check the connection, then try again.",
  );
  const [password, setPassword] = React.useState<string | null>(null);
  const running = React.useRef(false);

  async function print(format: PrintFormat, body: PaperPrintRequest) {
    if (running.current) return;
    running.current = true;
    setPassword(null);
    let meta: Meta = { itemCount: 0 };
    const ok = await run(async () => {
      meta = await withTotpStepUp(() =>
        format === "pdf"
          ? downloadPaperPrintPdf(body)
          : downloadBadgyPackage(body),
      );
    }).finally(() => {
      running.current = false;
    });
    if (!ok) return;
    feedback.success(doneText(format, meta.itemCount));
    if (meta.packagePassword) setPassword(meta.packagePassword);
    onPrinted();
    await queryClient.invalidateQueries({
      queryKey: queryKeys.idCards.all,
      refetchType: "all",
    });
  }

  return { print, message, busy: submitting, password };
}
