import { act, cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { KioskCheckIn } from "./kiosk-check-in";

const { replace } = vi.hoisted(() => ({ replace: vi.fn() }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
}));

vi.mock("@/lib/attendance-api", () => ({
  usePreviewQrCredential: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useQrCheckIn: () => ({ mutate: vi.fn(), isPending: false }),
  useQrCheckOut: () => ({ mutate: vi.fn(), isPending: false }),
}));

afterEach(() => {
  cleanup();
  replace.mockReset();
});

describe("KioskCheckIn", () => {
  it("sends the kiosk to its welcome screen when no card is in the address", async () => {
    render(<KioskCheckIn />);
    await act(async () => {
      await Promise.resolve();
    });

    expect(replace).toHaveBeenCalledOnce();
    expect(replace).toHaveBeenCalledWith("/kiosk");
  });
});
