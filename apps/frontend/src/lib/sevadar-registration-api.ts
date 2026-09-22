"use client";

import api from "@/lib/api";
import type { SevadarDetail, SevadarRegister } from "@/lib/api-types";
import { getApiErrorDetail } from "@/lib/api-error";
import { withTotpStepUp } from "@/lib/with-totp-step-up";

const REGISTRATION_ERROR = "Could not create sevadar";

export async function registerSevadar(
  body: SevadarRegister,
): Promise<SevadarDetail> {
  const { data } = await withTotpStepUp(() =>
    api.post<SevadarDetail>("/api/v1/sevadars/register", body),
  );
  return data;
}

export function registrationErrorMessage(error: unknown): string | null {
  if (error instanceof Error && error.name === "AbortError") return null;
  const detail = getApiErrorDetail(error);
  if (typeof detail === "string" && detail.trim()) return detail;
  if (
    detail &&
    typeof detail === "object" &&
    "message" in detail &&
    typeof detail.message === "string" &&
    detail.message.trim()
  ) {
    return detail.message;
  }
  if (typeof error === "object" && error !== null && "response" in error) {
    return REGISTRATION_ERROR;
  }
  if (error instanceof Error && error.message) return error.message;
  return REGISTRATION_ERROR;
}
