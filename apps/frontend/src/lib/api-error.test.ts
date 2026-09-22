import { describe, expect, it } from "vitest";
import { formatApiError, normalizeApiError } from "@/lib/api-error";

const FALLBACK = "Could not save changes.";

function axiosError(detail: unknown, status?: number) {
  return { response: { status, data: { detail } } };
}

describe("formatApiError", () => {
  it("returns an explicit HTTPException string unchanged", () => {
    expect(
      formatApiError(
        axiosError("Family and sangat person must belong to the same centre."),
        FALLBACK,
      ),
    ).toBe("Family and sangat person must belong to the same centre.");
  });

  it("names the field for a Pydantic validation error", () => {
    expect(
      formatApiError(
        axiosError([
          {
            type: "string_too_long",
            loc: ["body", "postcode"],
            msg: "String should have at most 4 characters",
          },
        ]),
        FALLBACK,
      ),
    ).toBe("Postcode: String should have at most 4 characters");
  });

  it("humanises underscored field names and joins several errors", () => {
    expect(
      formatApiError(
        axiosError([
          { loc: ["body", "first_name"], msg: "Field required" },
          {
            loc: ["body", "birth_year"],
            msg: "Input should be a valid integer",
          },
        ]),
        FALLBACK,
      ),
    ).toBe(
      "First name: Field required; Birth year: Input should be a valid integer",
    );
  });

  it("ignores array indexes and reports the named field", () => {
    expect(
      formatApiError(
        axiosError([
          { loc: ["body", "emergency_contacts", 0, "phone"], msg: "Too long" },
        ]),
        FALLBACK,
      ),
    ).toBe("Phone: Too long");
  });

  it("caps a long list and says how many were hidden", () => {
    const detail = ["a", "b", "c", "d", "e", "f"].map((field) => ({
      loc: ["body", field],
      msg: "Field required",
    }));
    expect(formatApiError(axiosError(detail), FALLBACK)).toBe(
      "A: Field required; B: Field required; C: Field required; " +
        "D: Field required (and 2 more)",
    );
  });

  it("falls back when the shape is unknown, empty or absent", () => {
    expect(formatApiError(axiosError(undefined), FALLBACK)).toBe(FALLBACK);
    expect(formatApiError(axiosError("   "), FALLBACK)).toBe(FALLBACK);
    expect(formatApiError(axiosError([]), FALLBACK)).toBe(FALLBACK);
    expect(formatApiError(axiosError([{ loc: ["body"] }]), FALLBACK)).toBe(
      FALLBACK,
    );
    expect(formatApiError(new Error("network"), FALLBACK)).toBe(FALLBACK);
  });
});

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
