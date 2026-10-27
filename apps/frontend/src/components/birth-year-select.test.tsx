import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BirthYearSelect } from "./birth-year-select";

afterEach(() => cleanup());

describe("BirthYearSelect", () => {
  it("offers years directly and reports the selected year", async () => {
    const user = userEvent.setup({ delay: null });
    const onChange = vi.fn();

    render(
      <BirthYearSelect
        value={null}
        onChange={onChange}
        minYear={2024}
        timeZone="Australia/Melbourne"
      />,
    );

    const select = screen.getByRole("combobox", { name: "Birth year" });
    expect(screen.queryByRole("spinbutton")).not.toBeInTheDocument();
    expect(screen.getByRole("option", { name: "2024" })).toBeInTheDocument();

    await user.selectOptions(select, "2024");
    expect(onChange).toHaveBeenCalledWith(2024);
  });

  it("keeps an existing legacy year available outside the normal range", () => {
    render(
      <BirthYearSelect
        value={1899}
        onChange={vi.fn()}
        minYear={1900}
        timeZone="Australia/Melbourne"
      />,
    );

    expect(screen.getByRole("option", { name: "1899" })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Birth year" })).toHaveValue(
      "1899",
    );
  });
});
