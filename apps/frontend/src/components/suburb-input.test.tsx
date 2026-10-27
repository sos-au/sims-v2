import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SuburbInput } from "./suburb-input";

const useSuburbs = vi.fn();

vi.mock("@/lib/suburbs-api", () => ({
  useSuburbs: (...args: unknown[]) => useSuburbs(...args),
}));

afterEach(() => cleanup());

beforeEach(() => {
  useSuburbs.mockReset();
  useSuburbs.mockReturnValue({
    data: [
      { name: "Carlton", postcode: "3053", state: "VIC" },
      { name: "Richmond", postcode: "3121", state: "VIC" },
    ],
    isLoading: false,
    isError: false,
  });
});

describe("SuburbInput", () => {
  it("selects only catalogue values and displays the derived postcode read-only", async () => {
    const user = userEvent.setup({ delay: null });
    const onChange = vi.fn();
    render(
      <SuburbInput
        value="Carlton"
        onChange={onChange}
        state="VIC"
        required
        placeholder="Household suburb"
      />,
    );

    const selector = screen.getByRole("combobox", { name: "Household suburb" });
    expect(selector).toBeRequired();
    await user.selectOptions(selector, "Richmond");

    expect(onChange).toHaveBeenCalledWith("Richmond");
    const postcode = screen.getByRole("textbox", {
      name: "Postcode (derived from suburb)",
    });
    expect(postcode).toHaveValue("3053");
    expect(postcode).toHaveAttribute("readonly");
    expect(postcode).toHaveAttribute("placeholder", "Postcode");
  });

  it("lays out suburb and postcode inline without a postcode label", () => {
    render(
      <SuburbInput
        value="Carlton"
        onChange={vi.fn()}
        state="VIC"
        inline
        placeholder="Suburb for new one-person household"
      />,
    );

    expect(screen.queryByText("Postcode", { selector: ".label" })).toBeNull();
    expect(
      screen.getByRole("textbox", { name: "Postcode (derived from suburb)" }),
    ).toHaveAttribute("placeholder", "Postcode");
  });

  it("shows a legacy value as unavailable instead of allowing free text", () => {
    render(
      <SuburbInput
        value="Oldtown"
        onChange={vi.fn()}
        state="VIC"
        placeholder="Household suburb"
      />,
    );

    expect(screen.getByRole("status")).toHaveTextContent(
      "not in the canonical list",
    );
    expect(
      screen.getByRole("combobox", { name: "Household suburb" }),
    ).toHaveValue("");
  });
});
