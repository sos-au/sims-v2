"use client";

import axios from "axios";
import api from "@/lib/api";
import type {
  MfaChallengeRequest,
  MfaEnrolBegin,
  MfaEnrolBeginRequest,
  MfaEnrolConfirm,
  MfaEnrolConfirmResponse,
  MfaStatusResponse,
} from "@/lib/api-types";

export async function isTotpStepUpRequired(error: unknown): Promise<boolean> {
  if (!axios.isAxiosError(error) || error.response?.status !== 403)
    return false;
  let data = error.response.data;
  if (data && typeof data.text === "function") {
    try {
      data = JSON.parse(await data.text());
    } catch {
      return false;
    }
  }
  const detail = data?.detail;
  return detail === "Requires TOTP step-up";
}

export async function fetchMfaStatus(): Promise<MfaStatusResponse> {
  const { data } = await api.get<MfaStatusResponse>("/api/v1/auth/mfa/status");
  return data;
}

export async function beginMfaEnrol(
  body: MfaEnrolBeginRequest = {},
): Promise<MfaEnrolBegin> {
  const { data } = await api.post<MfaEnrolBegin>(
    "/api/v1/auth/mfa/enrol/begin",
    body,
  );
  return data;
}

export async function confirmMfaEnrol(
  body: MfaEnrolConfirm,
): Promise<MfaEnrolConfirmResponse> {
  const { data } = await api.post<MfaEnrolConfirmResponse>(
    "/api/v1/auth/mfa/enrol/confirm",
    body,
  );
  return data;
}

export async function challengeMfa(
  body: MfaChallengeRequest,
): Promise<MfaStatusResponse> {
  const { data } = await api.post<MfaStatusResponse>(
    "/api/v1/auth/mfa/challenge",
    body,
  );
  return data;
}
