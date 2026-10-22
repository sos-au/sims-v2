import type { ComponentProps } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import { FamilySearchCombobox } from "./family-search-combobox";

const family = {
  id: "family-1",
  centre_id: "centre-1",
  suburb: "Craigieburn",
  sangat_count: 1,
  sevadar_count: 0,
  human_ref: "FAM-HBA-000001",
  sangats: [
    { id: "s-1", first_name: "Ravi", last_name: "Patel", is_sevadar: false },
  ],
};

vi.mock("@/lib/sangat-api", () => ({
  useFamilies: () => ({
    data: [family],
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
  }),
}));

function renderCombobox(
  props?: Partial<ComponentProps<typeof FamilySearchCombobox>>,
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const onChange = vi.fn();
  render(
    <QueryClientProvider client={queryClient}>
      <FamilySearchCombobox
        centreId="centre-1"
        value=""
        onChange={onChange}
        {...props}
      />
    </QueryClientProvider>,
  );
  return { onChange };
}

afterEach(() => cleanup());

describe("FamilySearchCombobox", () => {
  it("exposes a searchable combobox", () => {
    renderCombobox();
    expect(
      screen.getByRole("combobox", { name: "Find existing family" }),
    ).toBeInTheDocument();
    expect(
      screen.getByPlaceholderText("Search family name, suburb or phone…"),
    ).toBeInTheDocument();
  });

  it("commits a family selection from the result list", async () => {
    const user = userEvent.setup({ delay: null });
    const { onChange } = renderCombobox();

    await user.click(
      screen.getByRole("combobox", { name: "Find existing family" }),
    );
    fireEvent.mouseDown(
      screen.getByText(
        /Ravi Patel · Craigieburn · 1 member\(s\) · FAM-HBA-000001/,
      ),
    );

    expect(onChange).toHaveBeenCalledWith("family-1", family);
  });
});
