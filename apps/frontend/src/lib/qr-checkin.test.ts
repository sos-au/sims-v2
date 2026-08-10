import { describe, expect, it } from "vitest";
import { buildCheckInUrl, extractQrToken } from "@/lib/qr-checkin";

describe("buildCheckInUrl", () => {
  it("builds the same deep link used by card output", () => {
    expect(
      buildCheckInUrl("token:with spaces", "https://sims.example.test///"),
    ).toBe("https://sims.example.test/check-in?token=token%3Awith%20spaces");
  });
});

describe("extractQrToken", () => {
  it("keeps opaque tokens unchanged", () => {
    expect(extractQrToken("  opaque-token  ")).toBe("opaque-token");
  });

  it("extracts tokens from legacy card URLs", () => {
    expect(
      extractQrToken("https://sims.example.test/card?token=legacy%3A1"),
    ).toBe("legacy:1");
  });

  it("extracts tokens from check-in deep links", () => {
    expect(
      extractQrToken("https://sims.example.test/check-in?token=opaque-token"),
    ).toBe("opaque-token");
  });
});
