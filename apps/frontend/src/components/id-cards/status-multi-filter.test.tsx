import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StatusMultiFilter } from "./status-multi-filter";

afterEach(cleanup);

describe("StatusMultiFilter", () => {
  it("shows every status by its plain label with none chosen", () => {
    render(<StatusMultiFilter value={[]} onChange={vi.fn()} />);
    const group = screen.getByRole("group", { name: "Status" });
    const buttons = within(group).getAllByRole("button");
    expect(buttons.map((button) => button.textContent)).toEqual([
      "Not printed",
      "Printed",
      "Given to sevadar",
      "Damaged",
      "Revoked",
      "Returned",
      "Card damaged and returned",
      "Lost",
      "Replaced",
      "Cancelled",
    ]);
    for (const button of buttons) {
      expect(button).toHaveAttribute("aria-pressed", "false");
    }
  });

  it("adds and removes statuses one at a time", async () => {
    const user = userEvent.setup({ delay: null });
    const onChange = vi.fn();
    const { rerender } = render(
      <StatusMultiFilter value={["DRAFT"]} onChange={onChange} />,
    );
    expect(screen.getByRole("button", { name: "Not printed" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await user.click(screen.getByRole("button", { name: "Printed" }));
    expect(onChange).toHaveBeenLastCalledWith(["DRAFT", "PRINTED"]);
    rerender(
      <StatusMultiFilter value={["DRAFT", "PRINTED"]} onChange={onChange} />,
    );
    await user.click(screen.getByRole("button", { name: "Not printed" }));
    expect(onChange).toHaveBeenLastCalledWith(["PRINTED"]);
  });
});
