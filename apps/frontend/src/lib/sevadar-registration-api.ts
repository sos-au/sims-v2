"use client";

import axios from "axios";
import api from "@/lib/api";
import type { SevadarDetail, SevadarRegister } from "@/lib/api-types";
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
  if (axios.isAxiosError<{ detail?: unknown }>(error)) {
    const detail = error.response?.data?.detail;
    if (typeof detail === "string") return detail;
    if (
      detail &&
      typeof detail === "object" &&
      "message" in detail &&
      typeof detail.message === "string"
    ) {
      return detail.message;
    }
    return REGISTRATION_ERROR;
  }
  if (error instanceof Error && error.message) return error.message;
  return REGISTRATION_ERROR;
}
