import { describe, expect, it } from "vitest";
import { normalizeApiError } from "@/lib/api-error";

function axiosError(detail: unknown, status?: number) {
  return { response: { status, data: { detail } } };
}

describe("normalizeApiError", () => {
  const context = {
    title: "Could not save attendance",
    description: "Check the form and try again.",
  };

  it("returns field errors and a non-retryable validation result", () => {
    expect(
      normalizeApiError(
        axiosError(
          [{ loc: ["body", "attendance_date"], msg: "Date is required" }],
          422,
        ),
        context,
      ),
    ).toEqual({
      title: "Could not save attendance",
      description: "Attendance date: Date is required",
      fieldErrors: { attendance_date: "Date is required" },
      status: 422,
      retryable: false,
    });
  });

  it("classifies authentication and permission failures", () => {
    expect(
      normalizeApiError(axiosError("expired", 401), context),
    ).toMatchObject({
      title: "Sign-in required",
      action: "sign-in",
      retryable: false,
      status: 401,
    });
    expect(normalizeApiError(axiosError("denied", 403), context)).toMatchObject(
      {
        title: "Access required",
        action: "request-access",
        retryable: false,
        status: 403,
      },
    );
  });

  it("offers no refresh for a no active seva refusal", () => {
    const error = {
      isAxiosError: true,
      response: {
        status: 409,
        data: {
          detail: {
            code: "NO_ACTIVE_SEVA",
            message: "Please see the admin office.",
          },
        },
      },
    };
    const normalized = normalizeApiError(error, context);
    expect(normalized.description).toBe("Please see the admin office.");
    expect(normalized.action).toBeUndefined();
  });

  it("classifies conflicts, missing records, and server failures", () => {
    expect(
      normalizeApiError(axiosError("Already processed", 409), context),
    ).toMatchObject({
      description: "Already processed",
      action: "refresh",
      retryable: false,
      status: 409,
    });
    expect(
      normalizeApiError(axiosError(undefined, 404), context),
    ).toMatchObject({
      description: "Refresh the record and try again.",
      action: "refresh",
      retryable: false,
      status: 404,
    });
    expect(
      normalizeApiError(axiosError(undefined, 503), context),
    ).toMatchObject({
      description: "Check the form and try again.",
      action: "retry",
      retryable: true,
      status: 503,
    });
  });

  it("classifies a network failure without exposing the technical error", () => {
    expect(
      normalizeApiError(
        { code: "ERR_NETWORK", message: "AxiosError: Network Error" },
        context,
      ),
    ).toEqual({
      title: "Could not save attendance",
      description: "Check your connection, then retry.",
      retryable: true,
      action: "retry",
    });
  });
});
