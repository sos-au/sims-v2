import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import TodaysCountPage, { metadata } from "./page";

const has = vi.fn();

vi.mock("next/headers", () => ({
  cookies: async () => ({ has }),
}));

vi.mock("@/components/todays-count/todays-count-view", () => ({
  TodaysCountView: ({ hasSession }: { hasSession: boolean }) => (
    <p>{hasSession ? "session" : "no session"}</p>
  ),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("TodaysCountPage", () => {
  it("names the page", () => {
    expect(metadata.title).toBe("Today's count — SIMS");
  });

  it("tells the view whether a session cookie is present", async () => {
    has.mockReturnValue(true);
    render(await TodaysCountPage());
    expect(screen.getByText("session")).toBeVisible();
    expect(has).toHaveBeenCalledWith("sims_session");
  });

  it("tells the view when there is no session cookie", async () => {
    has.mockReturnValue(false);
    render(await TodaysCountPage());
    expect(screen.getByText("no session")).toBeVisible();
  });
});
