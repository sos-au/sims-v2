import * as React from "react";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LanguageSelector } from "./language-selector";

type TestLanguage = {
  id: string;
  code: string;
  name: string;
};

const languages: TestLanguage[] = [
  ["english", "English"],
  ["hindi", "Hindi"],
  ["punjabi", "Punjabi"],
  ["gujarati", "Gujarati"],
  ["sindhi", "Sindhi"],
  ["marathi", "Marathi"],
  ["urdu", "Urdu"],
  ["tagalog", "Tagalog"],
  ["nepali", "Nepali"],
  ["tamil", "Tamil"],
  ["bengali", "Bengali"],
  ["telugu", "Telugu"],
  ["sanskrit", "Sanskrit"],
  ["haryanvi", "Haryanvi"],
  ["dogri", "Dogri"],
  ["odia", "Odia"],
  ["german", "German"],
  ["spanish", "Spanish"],
  ["malay", "Malay"],
  ["indonesian", "Indonesian"],
  ["japanese", "Japanese"],
  ["french", "French"],
  ["korean", "Korean"],
  ["greek", "Greek"],
  ["macedonian", "Macedonian"],
  ["cebuano", "Cebuano"],
  ["bhojpuri", "Bhojpuri"],
  ["swahili", "Swahili"],
  ["arabic", "Arabic"],
  ["chinese", "Chinese"],
  ["italian", "Italian"],
  ["polish", "Polish"],
  ["marwari", "Marwari"],
  ["zulu", "Zulu"],
  ["pahari", "Pahari"],
].map(([code, name]) => ({ id: `id-${code}`, code, name }));
function ControlledSelector({
  onChange,
  ...props
}: React.ComponentProps<typeof LanguageSelector>) {
  const [selectedIds, setSelectedIds] = React.useState(props.selectedIds);
  return (
    <LanguageSelector
      {...props}
      selectedIds={selectedIds}
      onChange={(nextIds) => {
        onChange(nextIds);
        setSelectedIds(nextIds);
      }}
    />
  );
}

function renderSelector(
  overrides: Partial<React.ComponentProps<typeof LanguageSelector>> = {},
) {
  const onChange = vi.fn(overrides.onChange);
  render(
    <ControlledSelector
      languages={languages}
      selectedIds={[]}
      onChange={onChange}
      {...overrides}
    />,
  );
  return { onChange };
}

describe("LanguageSelector", () => {
  afterEach(() => cleanup());

  it("presents the three primary languages in the approved order", () => {
    renderSelector();

    const primary = screen.getByRole("group", { name: "Primary languages" });
    expect(
      within(primary)
        .getAllByRole("checkbox")
        .map((input) => input.getAttribute("aria-label")),
    ).toEqual(["English", "Hindi", "Punjabi"]);
  });

  it("reveals the remaining catalogue through a searchable Other control", async () => {
    const user = userEvent.setup({ delay: null });
    renderSelector();

    await user.click(screen.getByRole("button", { name: "Other languages" }));
    const other = screen.getByRole("group", { name: "Other languages" });
    const labels = within(other)
      .getAllByRole("checkbox")
      .map((input) => input.getAttribute("aria-label"));

    expect(labels).toEqual(
      languages
        .slice(3)
        .map((language) => language.name)
        .sort((a, b) => a.localeCompare(b)),
    );
    expect(
      within(other).getByRole("searchbox", { name: "Search other languages" }),
    ).toBeInTheDocument();
  });

  it("selects multiple languages and never emits an Other sentinel", async () => {
    const user = userEvent.setup({ delay: null });
    const { onChange } = renderSelector();

    await user.click(screen.getByRole("checkbox", { name: "English" }));
    await user.click(screen.getByRole("button", { name: "Other languages" }));
    await user.click(screen.getByRole("checkbox", { name: "Gujarati" }));
    await user.click(screen.getByRole("checkbox", { name: "French" }));

    expect(onChange).toHaveBeenLastCalledWith([
      "id-english",
      "id-gujarati",
      "id-french",
    ]);
    expect(onChange.mock.calls.flat()).not.toContain("other");
    expect(
      onChange.mock.calls.every(([ids]) => new Set(ids).size === ids.length),
    ).toBe(true);
  });
  it("supports keyboard opening, selection and closing", async () => {
    const user = userEvent.setup({ delay: null });
    const { onChange } = renderSelector();
    const trigger = screen.getByRole("button", { name: "Other languages" });

    trigger.focus();
    await user.keyboard("{Enter}");
    const other = screen.getByRole("group", { name: "Other languages" });
    const search = within(other).getByRole("searchbox", {
      name: "Search other languages",
    });
    expect(search).toHaveFocus();
    await user.type(search, "Tamil");
    await user.keyboard("{Tab}");
    await user.keyboard(" ");

    expect(onChange).toHaveBeenLastCalledWith(["id-tamil"]);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("group", { name: "Other languages" })).toBeNull();
    expect(trigger).toHaveFocus();
  });

  it("keeps existing primary and Other selections visible and removable", async () => {
    const user = userEvent.setup({ delay: null });
    const { onChange } = renderSelector({
      selectedIds: ["id-english", "id-gujarati"],
    });

    expect(screen.getByRole("checkbox", { name: "English" })).toBeChecked();
    expect(
      screen.getByRole("button", { name: "Remove Gujarati" }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Remove Gujarati" }));
    expect(onChange).toHaveBeenLastCalledWith(["id-english"]);
  });

  it("reports loading, error and empty catalogue states", () => {
    const { rerender } = render(
      <LanguageSelector
        languages={[]}
        selectedIds={[]}
        onChange={vi.fn()}
        isLoading
      />,
    );
    expect(screen.getByText("Loading languages…")).toBeInTheDocument();

    rerender(
      <LanguageSelector
        languages={[]}
        selectedIds={[]}
        onChange={vi.fn()}
        isError
      />,
    );
    expect(
      screen.getByText("Could not load languages. Refresh and try again."),
    ).toBeInTheDocument();

    rerender(
      <LanguageSelector languages={[]} selectedIds={[]} onChange={vi.fn()} />,
    );
    expect(
      screen.getByText(
        "No languages in the catalogue yet. Seed reference data, then refresh.",
      ),
    ).toBeInTheDocument();
  });
});
