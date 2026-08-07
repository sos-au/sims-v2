import { describe, expect, it } from "vitest";
import { extractQrToken } from "@/lib/qr-checkin";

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
