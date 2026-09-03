import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import CheckInSettingsPage from "./page";

const useCentre = vi.fn();
const useCurrentUser = vi.fn();
const useCertificateTypes = vi.fn();
const useCheckInRules = vi.fn();
const mutate = vi.fn();

vi.mock("@/components/centre-context", () => ({
  useCentre: () => useCentre(),
}));
vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => useCurrentUser(),
}));
vi.mock("@/lib/certificate-types-api", () => ({
  useCertificateTypes: () => useCertificateTypes(),
}));
vi.mock("@/lib/check-in-policy-api", () => ({
  useCheckInRules: () => useCheckInRules(),
  useUpsertCheckInRule: () => ({ mutate, isPending: false }),
}));
vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

beforeEach(() => {
  useCentre.mockReturnValue({
    centre: { id: "centre-mel", name: "Melbourne" },
    centreId: "centre-mel",
  });
  useCurrentUser.mockReturnValue({
    canInCentre: () => true,
    isLoading: false,
  });
  useCertificateTypes.mockReturnValue({
    data: [
      {
        id: "cert-wwcc",
        centre_id: "centre-mel",
        name: "Working With Children Check",
        code: "WWCC",
        requires_id_number: false,
        requires_expiry: true,
        show_on_report: true,
        is_active: true,
      },
    ],
    isLoading: false,
  });
  useCheckInRules.mockReturnValue({ data: [], isLoading: false });
  mutate.mockReset();
});

afterEach(() => {
  cleanup();
});

describe("CheckInSettingsPage", () => {
  it("hides backend certificate codes from the policy screen", () => {
    render(<CheckInSettingsPage />);

    expect(screen.getByText("Working With Children Check")).toBeVisible();
    expect(
      screen.getByText("Missing or expired records block check-in."),
    ).toBeVisible();
    expect(screen.queryByText("WWCC")).not.toBeInTheDocument();
  });
});
