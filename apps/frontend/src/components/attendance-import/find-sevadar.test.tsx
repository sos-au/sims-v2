import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SevadarCandidate } from "@/lib/attendance-intake-api";
import { FindSevadar } from "./find-sevadar";

const searchCalls: string[] = [];
let results: SevadarCandidate[] = [];
let more = false;

vi.mock("@/lib/attendance-intake-api", () => ({
  SEVADAR_SEARCH_MIN_CHARS: 2,
  useSevadarSearch: (q: string) => {
    searchCalls.push(q);
    return {
      data: q.trim().length >= 2 ? { items: results, more } : undefined,
      isFetching: false,
      isError: false,
    };
  },
}));

afterEach(() => {
  cleanup();
  searchCalls.length = 0;
  results = [];
  more = false;
});

function sevadar(id: string, name: string, status: string): SevadarCandidate {
  return {
    target_id: id,
    human_ref: `SVD-MEL-00000${id.slice(2)}`,
    display_name: name,
    status,
    mobile: "0412 345 678",
    email: null,
    signals: [],
    photo_url: null,
    centre_name: "Melbourne",
    profile_viewable: true,
  };
}

/** The name line of a sevadar, reference included ("SVD-MEL-000123 · Ravi Kumar"). */
function sevadarName(text: string) {
  return (_: string, node: Element | null) =>
    node?.tagName === "STRONG" && node.textContent === text;
}

describe("FindSevadar", () => {
  it("searches all sevadars, whatever their status", async () => {
    results = [
      sevadar("s-1", "Rajesh Kumar", "Active"),
      sevadar("s-3", "Ravi Kumar", "Blocked"),
      sevadar("s-2", "Asha Kumar", "On Break"),
    ];
    render(<FindSevadar onChoose={vi.fn()} onClose={vi.fn()} />);
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Kumar",
    );
    expect(searchCalls.at(-1)).toBe("Kumar");
    expect(screen.getAllByRole("button", { name: /Kumar/ })).toHaveLength(3);
  });

  it("ends the results with a line when more sevadars matched", async () => {
    results = [sevadar("s-1", "Rajesh Kumar", "Active")];
    more = true;
    render(<FindSevadar onChoose={vi.fn()} onClose={vi.fn()} />);
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Kumar",
    );
    expect(
      screen.getByText(
        "Showing the first 20. Type more of the name or the mobile to narrow the list.",
      ),
    ).toBeInTheDocument();
  });

  it("adds nothing when every match is shown", async () => {
    results = [sevadar("s-1", "Rajesh Kumar", "Active")];
    render(<FindSevadar onChoose={vi.fn()} onClose={vi.fn()} />);
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Kumar",
    );
    expect(screen.queryByText(/Showing the first/)).not.toBeInTheDocument();
  });

  it("shows the status beside each name", async () => {
    results = [sevadar("s-3", "Ravi Kumar", "Blocked")];
    render(<FindSevadar onChoose={vi.fn()} onClose={vi.fn()} />);
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Ravi",
    );
    const choice = screen.getByRole("button", { name: /Ravi Kumar/ });
    expect(within(choice).getByText("Blocked")).toBeInTheDocument();
  });

  it("shows the reference before each name, so equal names differ", async () => {
    results = [
      {
        ...sevadar("s-1", "Ravi Kumar", "Active"),
        human_ref: "SVD-MEL-000123",
      },
      {
        ...sevadar("s-2", "Ravi Kumar", "Active"),
        human_ref: "SVD-MEL-000456",
      },
    ];
    render(<FindSevadar onChoose={vi.fn()} onClose={vi.fn()} />);
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Ravi",
    );
    const [first, second] = screen.getAllByRole("button", {
      name: /Ravi Kumar/,
    });
    expect(
      within(first).getByText(sevadarName("SVD-MEL-000123 · Ravi Kumar")),
    ).toBeVisible();
    expect(
      within(second).getByText(sevadarName("SVD-MEL-000456 · Ravi Kumar")),
    ).toBeVisible();
  });

  it("hands the chosen sevadar back", async () => {
    const chosen = sevadar("s-3", "Ravi Kumar", "Blocked");
    results = [chosen];
    const onChoose = vi.fn();
    render(<FindSevadar onChoose={onChoose} onClose={vi.fn()} />);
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
    render(<FindSevadar profiles onChoose={onChoose} onClose={vi.fn()} />);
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
    render(<FindSevadar onChoose={vi.fn()} onClose={vi.fn()} />);
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Ravi",
    );
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("says when nobody matches the search", async () => {
    render(<FindSevadar onChoose={vi.fn()} onClose={vi.fn()} />);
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

describe("FindSevadar photos", () => {
  it("shows the photo of a result, or the no-photo frame when there is none", async () => {
    results = [
      {
        ...sevadar("s-1", "Rajesh Kumar", "Active"),
        photo_url: "/api/v1/files/f-1?variant=thumbnail",
      },
      sevadar("s-2", "Rajesh Kumar", "Active"),
    ];
    render(<FindSevadar onChoose={vi.fn()} onClose={vi.fn()} />);
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Kumar",
    );
    const [withPhoto, without] = screen.getAllByRole("button", {
      name: /Rajesh Kumar/,
    });
    expect(withPhoto.querySelector(".import-photo img")).toHaveAttribute(
      "src",
      expect.stringContaining("/api/v1/files/f-1?variant=thumbnail"),
    );
    expect(without.querySelector(".import-photo img")).toBeNull();
    expect(without.querySelector(".import-photo")).toHaveTextContent(
      "No photo",
    );
    expect(
      screen.getAllByRole("button", { name: /Rajesh Kumar/ }),
    ).toHaveLength(2);
    expect(document.querySelectorAll("button div, span div")).toHaveLength(0);
    expect(withPhoto).toHaveAccessibleName(/^SVD-MEL-000001 · Rajesh Kumar/);
    expect(withPhoto).not.toHaveAccessibleName(/no photo/);
    expect(without).toHaveAccessibleName(
      /^SVD-.* · Rajesh Kumar.*\(no photo\)$/,
    );
  });
});

describe("FindSevadar centre", () => {
  it("names the centre of every result", async () => {
    results = [
      {
        ...sevadar("s-1", "Rajesh Kumar", "Active"),
        centre_name: "Sydney",
      },
      sevadar("s-2", "Rajesh Kumar", "Active"),
    ];
    render(<FindSevadar onChoose={vi.fn()} onClose={vi.fn()} />);
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Kumar",
    );
    const [interstate, local] = screen.getAllByRole("button", {
      name: /Rajesh Kumar/,
    });
    expect(interstate).toHaveAccessibleName(
      /Rajesh Kumar.*Centre: Sydney.*\(no photo\)$/,
    );
    expect(local).toHaveAccessibleName(
      /Rajesh Kumar.*Centre: Melbourne.*\(no photo\)$/,
    );
  });
});

describe("FindSevadar profile links for another centre", () => {
  it("shows View profile only for results the server marks as viewable", async () => {
    results = [
      { ...sevadar("s-1", "Rajesh Kumar", "Active"), profile_viewable: false },
      sevadar("s-2", "Rajesh Kumar", "Active"),
    ];
    render(<FindSevadar profiles onChoose={vi.fn()} onClose={vi.fn()} />);
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Kumar",
    );
    const links = screen.getAllByRole("link", { name: /profile/ });
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute("href", "/sevadars/s-2");
  });
});
