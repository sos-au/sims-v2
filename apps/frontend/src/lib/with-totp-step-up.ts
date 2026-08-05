"use client";

import axios from "axios";
import { challengeMfa, isTotpStepUpRequired } from "@/lib/mfa-api";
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
      if (axios.isAxiosError(challengeError)) {
        const detail = challengeError.response?.data?.detail;
        throw new Error(
          typeof detail === "string" ? detail : "Invalid authenticator code",
        );
      }
      throw challengeError;
    }
    return await action();
  }
}
