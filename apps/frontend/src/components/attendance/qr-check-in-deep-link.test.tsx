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
    const error = Object.assign(new Error("QR credential not found"), {
      isAxiosError: true,
      response: { status: 404, data: { detail: "QR credential not found" } },
    });
    post.mockRejectedValueOnce(error);

    renderWithClient("invalid-token");

    const alert = await waitFor(() => screen.getByRole("alert"));
    expect(alert).toHaveTextContent("Attendance not recorded");
    expect(alert).toHaveTextContent("Sevadar not found");
    expect(post).toHaveBeenCalledTimes(1);
  });
});
