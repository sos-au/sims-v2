"use client";

import * as React from "react";
import { isCancelledPrompt, serverMessage } from "./server-message";

/**
 * Runs a dialog's server call and keeps the refusal text for the dialog to
 * show. A closed authenticator prompt is the operator's own choice, so it
 * leaves no message.
 */
export function useDialogSubmit(fallback: string) {
  const [error, setError] = React.useState<string | null>(null);
  const [submitting, setSubmitting] = React.useState(false);

  async function run(task: () => Promise<unknown>): Promise<boolean> {
    setError(null);
    setSubmitting(true);
    try {
      await task();
      return true;
    } catch (caught) {
      if (!isCancelledPrompt(caught)) setError(serverMessage(caught, fallback));
      return false;
    } finally {
      setSubmitting(false);
    }
  }

  return { error, setError, submitting, run };
}
