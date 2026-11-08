"use client";

import * as React from "react";
import { isCancelledPrompt, serverMessage } from "./server-message";

/**
 * Runs a dialog's server call and keeps the message the dialog shows: a
 * missing-input note from the form, or the server's refusal text. The note
 * clears as soon as the operator changes the input; the server's text stays
 * until the next attempt. A closed authenticator prompt is the operator's own
 * choice, so it leaves no message.
 */
export function useDialogSubmit(fallback: string) {
  const [serverError, setServerError] = React.useState<string | null>(null);
  const [problem, setProblem] = React.useState<string | null>(null);
  const [submitting, setSubmitting] = React.useState(false);

  function reject(note: string) {
    setServerError(null);
    setProblem(note);
  }

  function clearProblem() {
    setProblem(null);
  }

  async function run(task: () => Promise<unknown>): Promise<boolean> {
    setProblem(null);
    setServerError(null);
    setSubmitting(true);
    try {
      await task();
      return true;
    } catch (caught) {
      if (!isCancelledPrompt(caught)) {
        setServerError(serverMessage(caught, fallback));
      }
      return false;
    } finally {
      setSubmitting(false);
    }
  }

  return {
    message: problem ?? serverError,
    submitting,
    run,
    reject,
    clearProblem,
  };
}
