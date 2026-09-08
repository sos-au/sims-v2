import { afterEach, describe, expect, it, vi } from "vitest";
import { buildCheckInUrl, extractQrToken } from "@/lib/qr-checkin";

const legacyToken = "A".repeat(28);
const canonicalToken = "Abc_123-def";

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("buildCheckInUrl", () => {
  it("builds the same deep link used by card output", () => {
    expect(
      buildCheckInUrl("token:with spaces", "https://sims.example.test///"),
    ).toBe("https://sims.example.test/check-in?token=token%3Awith%20spaces");
  });
});

describe("extractQrToken", () => {
  it("keeps valid opaque tokens unchanged", () => {
    expect(extractQrToken("  opaque-token  ")).toBe("opaque-token");
  });

  it("extracts an exact legacy path token, including a trailing slash", () => {
    expect(
      extractQrToken(`http://sims.sots.local/qr_code/${legacyToken}/`),
    ).toBe(legacyToken);
  });

  it("uses the configured legacy hostname", () => {
    vi.stubEnv("NEXT_PUBLIC_LEGACY_QR_HOST", "legacy.example.test");
    expect(
      extractQrToken(`http://legacy.example.test/qr_code/${legacyToken}`),
    ).toBe(legacyToken);
    expect(
      extractQrToken(`http://sims.sots.local/qr_code/${legacyToken}`),
    ).toBe("");
  });

  it.each(["token", "qr", "qr_code"])(
    "extracts the canonical %s query parameter",
    (key) => {
      expect(
        extractQrToken(
          `https://localhost:3000/check-in?${key}=${encodeURIComponent(canonicalToken)}`,
        ),
      ).toBe(canonicalToken);
    },
  );

  it("decodes a query value once and rejects a double-encoded value", () => {
    expect(
      extractQrToken(
        "https://localhost:3000/check-in?token=Abc%5F123-def",
      ),
    ).toBe(canonicalToken);
    expect(
      extractQrToken(
        "https://localhost:3000/check-in?token=Abc%255F123-def",
      ),
    ).toBe("");
  });

  it.each([
    `http://attacker.example/qr_code/${legacyToken}`,
    `http://sims.sots.local/wrong/${legacyToken}`,
    `http://sims.sots.local/qr_code/${legacyToken.slice(1)}`,
    `http://sims.sots.local/qr_code/${legacyToken}A`,
    `http://sims.sots.local/qr_code/${legacyToken}#fragment`,
    "https://localhost:3000/check-in?token=",
    "https://localhost:3000/check-in?token=bad%21token",
    `https://localhost:3000/check-in?token=${"A".repeat(129)}`,
    "opaque-token#fragment",
  ])("rejects unsafe QR input %s", (value) => {
    expect(extractQrToken(value)).toBe("");
  });

  it("does not accept query tokens on the legacy path", () => {
    expect(
      extractQrToken(
        `http://sims.sots.local/qr_code/${legacyToken}?token=${canonicalToken}`,
      ),
    ).toBe("");
  });
});
