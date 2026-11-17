import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SevadarCandidate } from "@/lib/attendance-intake-api";
import { FindSevadar } from "./find-sevadar";

const searchCalls: Array<[string | null, string]> = [];
let results: SevadarCandidate[] = [];

vi.mock("@/lib/attendance-intake-api", () => ({
  SEVADAR_SEARCH_MIN_CHARS: 2,
  useSevadarSearch: (centreId: string | null, q: string) => {
    searchCalls.push([centreId, q]);
    return {
      data: q.trim().length >= 2 ? results : undefined,
      isFetching: false,
      isError: false,
    };
  },
}));

afterEach(() => {
  cleanup();
  searchCalls.length = 0;
  results = [];
});

function sevadar(id: string, name: string, status: string): SevadarCandidate {
  return {
    target_id: id,
    display_name: name,
    status,
    mobile: "0412 345 678",
    email: null,
    signals: [],
  };
}

describe("FindSevadar", () => {
  it("searches all sevadars of the centre, whatever their status", async () => {
    results = [
      sevadar("s-1", "Rajesh Kumar", "Active"),
      sevadar("s-3", "Ravi Kumar", "Blocked"),
      sevadar("s-2", "Asha Kumar", "On Break"),
    ];
    render(<FindSevadar centreId="c-1" onChoose={vi.fn()} onClose={vi.fn()} />);
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Kumar",
    );
    expect(searchCalls.at(-1)).toEqual(["c-1", "Kumar"]);
    expect(screen.getAllByRole("button", { name: /Kumar/ })).toHaveLength(3);
  });

  it("shows the status beside each name", async () => {
    results = [sevadar("s-3", "Ravi Kumar", "Blocked")];
    render(<FindSevadar centreId="c-1" onChoose={vi.fn()} onClose={vi.fn()} />);
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Ravi",
    );
    const choice = screen.getByRole("button", { name: /Ravi Kumar/ });
    expect(within(choice).getByText("Blocked")).toBeInTheDocument();
  });

  it("hands the chosen sevadar back", async () => {
    const chosen = sevadar("s-3", "Ravi Kumar", "Blocked");
    results = [chosen];
    const onChoose = vi.fn();
    render(
      <FindSevadar centreId="c-1" onChoose={onChoose} onClose={vi.fn()} />,
    );
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Ravi",
    );
    await userEvent.click(screen.getByRole("button", { name: /Ravi Kumar/ }));
    expect(onChoose).toHaveBeenCalledWith(chosen);
  });

  it("links each result to the profile without choosing it", async () => {
    results = [sevadar("s-3", "Ravi Kumar", "Blocked")];
    const onChoose = vi.fn();
    render(
      <FindSevadar
        centreId="c-1"
        profiles
        onChoose={onChoose}
        onClose={vi.fn()}
      />,
    );
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Ravi",
    );
    const link = screen.getByRole("link", {
      name: "View Ravi Kumar's profile (opens in a new tab)",
    });
    expect(link).toHaveAttribute("href", "/sevadars/s-3");
    expect(link).toHaveAttribute("target", "_blank");
    await userEvent.click(link);
    expect(onChoose).not.toHaveBeenCalled();
  });

  it("adds no profile link unless asked", async () => {
    results = [sevadar("s-3", "Ravi Kumar", "Blocked")];
    render(<FindSevadar centreId="c-1" onChoose={vi.fn()} onClose={vi.fn()} />);
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Ravi",
    );
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("says when nobody matches the search", async () => {
    render(<FindSevadar centreId="c-1" onChoose={vi.fn()} onClose={vi.fn()} />);
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Zed",
    );
    expect(
      screen.getByText(
        "No sevadar found for “Zed”. Check the spelling, or search by mobile.",
      ),
    ).toBeInTheDocument();
  });
});
