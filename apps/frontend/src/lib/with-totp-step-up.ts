"use client";

import { challengeMfa, isTotpStepUpRequired } from "@/lib/mfa-api";
import { normalizeApiError } from "@/lib/api-error";
import { promptTotpCode } from "@/lib/mfa-challenge-bus";

/**
 * Run ``action``. On privileged TOTP step-up 403, prompt for a code, elevate
 * the session, and retry once.
 */
export async function withTotpStepUp<T>(action: () => Promise<T>): Promise<T> {
  try {
    return await action();
  } catch (error) {
    if (!(await isTotpStepUpRequired(error))) throw error;
    const code = await promptTotpCode();
    try {
      await challengeMfa({ code });
    } catch (challengeError) {
      const normalized = normalizeApiError(challengeError, {
        title: "Authenticator verification failed",
        description: "Enter a valid authenticator code and try again.",
      });
      throw new Error(normalized.description);
    }
    return await action();
  }
}
