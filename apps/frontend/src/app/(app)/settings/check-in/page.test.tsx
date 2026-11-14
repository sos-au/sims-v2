import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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
  it("has no kicker above the title", () => {
    render(<CheckInSettingsPage />);

    const title = screen.getByRole("heading", {
      level: 1,
      name: "Check-in Policy",
    });
    expect(title.previousElementSibling).toBeNull();
  });

  it("has no kicker above the title when the user lacks permission", () => {
    useCurrentUser.mockReturnValue({
      canInCentre: () => false,
      isLoading: false,
    });
    render(<CheckInSettingsPage />);

    const title = screen.getByRole("heading", {
      level: 1,
      name: "Check-in Policy",
    });
    expect(title.previousElementSibling).toBeNull();
  });

  it("hides backend certificate codes from the policy screen", () => {
    render(<CheckInSettingsPage />);

    const certificateName = screen.getByText("Working With Children Check");
    expect(certificateName).toBeVisible();
    expect(
      screen.getByText("Missing or expired records block check-in."),
    ).toBeVisible();
    const certificateRow = certificateName.closest("label");
    if (!certificateRow) throw new Error("Certificate policy row is missing");
    expect(certificateRow).not.toHaveTextContent("WWCC");
    expect(
      screen.getByRole("checkbox", {
        name: /Working With Children Check/,
      }),
    ).not.toHaveAccessibleName(/WWCC/);
  });

  it("explains that the Tour rule needs a dated Tour to apply", () => {
    render(<CheckInSettingsPage />);

    const help = screen
      .getByText("Require active Tour assignment")
      .closest(".settings-policy-copy")!
      .querySelector(".settings-help")!.textContent!;

    expect(help).toMatch(/only while a Master Tour is running at this centre/i);
    expect(help).toMatch(/both a start and an end date/i);
    expect(help).toMatch(/lets check-ins through/i);
  });
});

describe("CheckInSettingsPage active seva rule", () => {
  it("shows the rule off until an admin turns it on", () => {
    render(<CheckInSettingsPage />);

    const box = screen.getByRole("checkbox", {
      name: /Active seva needed to record attendance/,
    });
    expect(box).not.toBeChecked();
  });

  it("turns the rule on without a certificate or dates", async () => {
    render(<CheckInSettingsPage />);

    await userEvent.click(
      screen.getByRole("checkbox", {
        name: /Active seva needed to record attendance/,
      }),
    );

    expect(mutate).toHaveBeenCalledWith(
      {
        centre_id: "centre-mel",
        rule_type: "REQUIRED_ACTIVE_SEVA",
        is_active: true,
        certificate_type_id: null,
        effective_from: null,
        effective_to: null,
      },
      expect.any(Object),
    );
  });

  it("shows the rule on when it is switched on", () => {
    useCheckInRules.mockReturnValue({
      data: [
        {
          id: "r1",
          centre_id: "centre-mel",
          rule_type: "REQUIRED_ACTIVE_SEVA",
          is_active: true,
        },
      ],
      isLoading: false,
    });
    render(<CheckInSettingsPage />);

    expect(
      screen.getByRole("checkbox", {
        name: /Active seva needed to record attendance/,
      }),
    ).toBeChecked();
  });
});
