import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { Button } from "./button";

describe("Button", () => {
  it("exposes its accessible name and click handler", async () => {
    const user = userEvent.setup({ delay: null });
    const onClick = vi.fn();

    render(<Button onClick={onClick}>Save changes</Button>);

    const button = screen.getByRole("button", { name: "Save changes" });
    expect(button).toHaveAccessibleName("Save changes");

    await user.click(button);
    expect(onClick).toHaveBeenCalledTimes(1);
  });
});
