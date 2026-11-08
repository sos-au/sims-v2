import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { QrCheckIn } from "./qr-check-in";

const { post } = vi.hoisted(() => ({ post: vi.fn() }));

vi.mock("@/lib/api", () => ({
  default: { post },
  fileUrl: () => undefined,
}));

function renderWithClient(initialToken: string) {
  const queryClient = new QueryClient();
  render(
    <QueryClientProvider client={queryClient}>
      <QrCheckIn initialToken={initialToken} />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  post.mockReset();
});

describe("QrCheckIn deep links", () => {
  it("shows the not-found outcome without retrying the preview", async () => {
    const error = Object.assign(new Error("not found"), {
      isAxiosError: true,
      response: {
        status: 404,
        data: {
          detail:
            "Scan QR code cannot be completed because SIMS does not recognise this QR code. Ask the sevadar for their current card, or find the sevadar by name, then try again.",
        },
      },
    });
    post.mockRejectedValueOnce(error);

    renderWithClient("invalid-token");

    expect(
      await waitFor(() =>
        screen.getByRole("heading", { name: "Attendance not recorded" }),
      ),
    ).toBeVisible();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Scan QR code cannot be completed because SIMS does not recognise this QR code. Ask the sevadar for their current card, or find the sevadar by name, then try again.",
    );
  });

  it("shows a successful preview", async () => {
    post.mockResolvedValueOnce({
      data: {
        person: {
          display_name: "Aditi Shah",
          human_ref: "SVD-MEL-000002",
          simsv1_sevadar_id: 9105,
          simsv1_card_id: "39105",
          photo_url: null,
        },
        centre_id: "centre-id",
        credential_kind: "OPAQUE",
        credential_expires_at: null,
        attendance_status: "NONE",
        attendance_started_at: null,
        person_status: "Active",
        blocked_reason: null,
        gates: [],
        can_check_in: true,
        pool_seva: null,
        centre_timezone: "Australia/Melbourne",
      },
    });

    renderWithClient("opaque-token");

    expect(
      await screen.findByRole("heading", { name: "Attendance check in" }),
    ).toBeVisible();
    expect(screen.getByText("Aditi Shah")).toBeVisible();
  });
});
