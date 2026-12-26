import * as React from "react";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axios, { AxiosHeaders } from "axios";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SignInPage from "@/app/sign-in/[[...sign-in]]/page";
import ChangePasswordPage from "@/app/change-password/page";
import SignUpPage from "@/app/sign-up/[[...sign-up]]/page";
import api, { applyAuthenticatedSession, setCsrfToken } from "@/lib/api";

const replace = vi.fn();
const post = vi.mocked(api.post);
const searchParams = new URLSearchParams();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace, refresh: vi.fn() }),
  useSearchParams: () => searchParams,
}));

vi.mock("@/lib/api", () => ({
  default: { post: vi.fn() },
  applyAuthenticatedSession: vi.fn(),
  setCsrfToken: vi.fn(),
}));

vi.mock("@/components/icon", () => ({
  Icon: ({ name }: { name: string }) => <span data-testid={`icon-${name}`} />,
}));

afterEach(() => {
  cleanup();
  replace.mockReset();
  post.mockReset();
  vi.mocked(applyAuthenticatedSession).mockReset();
  vi.mocked(setCsrfToken).mockReset();
  searchParams.delete("redirect_url");
});

beforeEach(() => {
  window.history.replaceState({}, "", "/sign-in");
});

describe("authentication pages", () => {
  it("keeps managed registration on a labelled surface with a working sign-in link", () => {
    render(<SignUpPage />);
    const surface = screen.getByRole("region", {
      name: "Account creation is managed",
    });
    expect(surface).toHaveClass("MuiPaper-root");
    expect(screen.getByRole("link", { name: "Go to sign in" })).toHaveAttribute(
      "href",
      "/sign-in",
    );
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });
  it("redirects forced-change login to the password page and preserves a safe target", async () => {
    window.history.replaceState(
      {},
      "",
      "/sign-in?redirect_url=%2Fsettings%3Ftab%3Dusers%23security",
    );
    post.mockResolvedValue({
      data: { csrf_token: "csrf", password_change_required: true },
    } as never);
    const user = userEvent.setup({ delay: null });
    render(<SignInPage />);

    await user.type(screen.getByLabelText("Username"), "operator");
    await user.type(screen.getByLabelText("Password"), "password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith(
        "/change-password?redirect_url=%2Fsettings%3Ftab%3Dusers%23security",
      ),
    );
    expect(applyAuthenticatedSession).toHaveBeenCalledWith("csrf");
  });

  it("rejects sign-in errors without exposing server details", async () => {
    post.mockRejectedValue(new Error("backend secret"));
    const user = userEvent.setup({ delay: null });
    render(<SignInPage />);

    await user.type(screen.getByLabelText("Username"), "operator");
    await user.type(screen.getByLabelText("Password"), "password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(
      await screen.findByText("Invalid username or password."),
    ).toBeVisible();
    expect(screen.queryByText("backend secret")).toBeNull();
  });

  it("submits password change, clears CSRF and returns to sign-in", async () => {
    searchParams.set("redirect_url", "/sangat");
    post.mockResolvedValue({ data: { status: "ok" } } as never);
    const user = userEvent.setup({ delay: null });
    render(<ChangePasswordPage />);

    await user.type(
      screen.getByLabelText("Current password"),
      "legacy password",
    );
    await user.type(
      screen.getByLabelText("New password"),
      "a sufficiently long password",
    );
    await user.type(
      screen.getByLabelText("Confirm new password"),
      "a sufficiently long password",
    );
    await user.click(screen.getByRole("button", { name: "Change password" }));

    await waitFor(() => expect(setCsrfToken).toHaveBeenCalledWith(null));
    expect(replace).toHaveBeenCalledWith("/sign-in?redirect_url=%2Fsangat");
  });

  it("uses the safe fallback for an external return target and shows API errors", async () => {
    searchParams.set("redirect_url", "https://attacker.invalid/steal");
    const error = new axios.AxiosError(
      "bad request",
      "ERR_BAD_REQUEST",
      undefined,
      undefined,
      {
        status: 400,
        data: { detail: "Password does not meet policy." },
        headers: {},
        config: { headers: new AxiosHeaders() },
        statusText: "Bad Request",
      },
    );
    post.mockRejectedValue(error);
    const user = userEvent.setup({ delay: null });
    render(<ChangePasswordPage />);

    await user.type(
      screen.getByLabelText("Current password"),
      "legacy password",
    );
    await user.type(
      screen.getByLabelText("New password"),
      "a sufficiently long password",
    );
    await user.type(
      screen.getByLabelText("Confirm new password"),
      "a sufficiently long password",
    );
    await user.click(screen.getByRole("button", { name: "Change password" }));

    expect(
      await screen.findByText("Password does not meet policy."),
    ).toBeVisible();
    expect(replace).not.toHaveBeenCalled();
  });
});
