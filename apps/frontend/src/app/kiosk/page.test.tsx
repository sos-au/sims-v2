import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import KioskWelcomePage from "./page";

afterEach(() => {
  cleanup();
});

describe("KioskWelcomePage", () => {
  it("shows the name, version and scan prompt, with nothing to press", () => {
    render(<KioskWelcomePage />);

    expect(
      screen.getByRole("heading", { level: 1, name: "SIMS" }),
    ).toBeVisible();
    expect(screen.getByText(/^v\S+$/)).toBeVisible();
    expect(screen.getByText("Please scan your card to continue")).toBeVisible();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});
