import { describe, expect, it } from "vitest";
import { formatApiError } from "@/lib/api-error";

const FALLBACK = "Could not save changes.";

function axiosError(detail: unknown) {
  return { response: { data: { detail } } };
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
