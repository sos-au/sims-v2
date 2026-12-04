import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AcceptClearItem } from "@/lib/attendance-intake-api";
import { useAcceptClearReview } from "./accept-clear-review";

type ReviewProps = Parameters<typeof useAcceptClearReview>[0];

// The page puts the button in its row of buttons and the panel below the row.
function AcceptClearReview(props: ReviewProps) {
  const review = useAcceptClearReview(props);
  return (
    <>
      <div data-testid="row">
        {review.button}
        <button type="button">Next</button>
      </div>
      {review.panel}
    </>
  );
}

let perms = new Set(["attendance_import.read", "attendance_import.bulk"]);
const previewMutate = vi.fn();
const applyMutate = vi.fn();

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    user: { database_centre_id: "c-db" },
    isLoading: false,
    can: (p: string | string[]) => [p].flat().some((x) => perms.has(x)),
    canInCentre: (p: string | string[]) => [p].flat().some((x) => perms.has(x)),
  }),
}));

vi.mock("@/lib/attendance-intake-api", () => ({
  useAcceptClearPreview: () => ({ mutate: previewMutate, isPending: false }),
  useApplyAcceptClear: () => ({ mutate: applyMutate, isPending: false }),
}));

afterEach(() => {
  cleanup();
  previewMutate.mockReset();
  applyMutate.mockReset();
  perms = new Set(["attendance_import.read", "attendance_import.bulk"]);
});

function item(
  key: string,
  first: string,
  sevadar: string,
  rows: number,
): AcceptClearItem {
  return {
    person_key: key,
    target_id: `s-${key}`,
    human_ref: `SVD-MEL-00000${key.charCodeAt(0) - 96}`,
    display_name: sevadar,
    first_name: first,
    last_name: "Kumar",
    mobile: "0412 345 679",
    signals: ["mobile_exact", "first_name_exact"],
    centre_name: "Melbourne",
    rows: Array.from({ length: rows }, (_, n) => ({
      record_id: `${key}-${n}`,
      row_version: 1,
    })),
  };
}

const ITEMS = [
  item("a", "Raj", "Rajesh Kumar", 40),
  item("b", "Asha", "Asha Kumar", 2),
  item("c", "Ravi", "Ravi Kumar", 1),
];

function previewReturns(items: AcceptClearItem[]) {
  previewMutate.mockImplementation((_body, options) =>
    options.onSuccess(items),
  );
}

describe("AcceptClearReview", () => {
  it("is hidden while no person is clear", () => {
    render(<AcceptClearReview bulkPeople={0} onActed={vi.fn()} />);
    expect(screen.queryByRole("button", { name: /Accept clear/ })).toBeNull();
  });

  it("is hidden without the bulk permission", () => {
    perms = new Set(["attendance_import.read", "attendance_import.match"]);
    render(<AcceptClearReview bulkPeople={312} onActed={vi.fn()} />);
    expect(screen.queryByRole("button", { name: /Accept clear/ })).toBeNull();
  });

  it("hides itself, with no message, when the server refuses the preview", async () => {
    previewMutate.mockImplementation((_body, options) =>
      options.onError({
        response: {
          status: 409,
          data: {
            detail:
              "Accept clear matches is not available until the safety threshold is set.",
          },
        },
      }),
    );
    render(<AcceptClearReview bulkPeople={312} onActed={vi.fn()} />);
    await userEvent.click(
      screen.getByRole("button", { name: "Accept clear matches (312 people)" }),
    );
    expect(screen.queryByRole("button", { name: /Accept clear/ })).toBeNull();
    expect(
      screen.queryByText(
        "Accept clear matches is not available until the safety threshold is set.",
      ),
    ).toBeNull();
  });

  it("opens a review list with every person ticked", async () => {
    previewReturns(ITEMS);
    render(<AcceptClearReview bulkPeople={3} onActed={vi.fn()} />);
    await userEvent.click(
      screen.getByRole("button", { name: "Accept clear matches (3 people)" }),
    );
    expect(previewMutate).toHaveBeenCalledWith(undefined, expect.anything());
    const boxes = screen.getAllByRole("checkbox");
    expect(boxes).toHaveLength(3);
    for (const box of boxes) expect(box).toBeChecked();
    expect(screen.getByText("Raj Kumar · 0412 345 679")).toBeInTheDocument();
    expect(screen.getByText("SVD-MEL-000001 ·")).toBeInTheDocument();
    expect(screen.getByText("Rajesh Kumar")).toBeInTheDocument();
    expect(document.querySelector(".import-choice__reasons")).toHaveTextContent(
      /^Same first name · Same mobile$/,
    );
    expect(screen.getByText("40 check-ins")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Match 3 people (43 check-ins)" }),
    ).toBeInTheDocument();
  });

  it("stacks each person on phones, every value named for screen readers", async () => {
    previewReturns([ITEMS[0]]);
    render(<AcceptClearReview bulkPeople={1} onActed={vi.fn()} />);
    await userEvent.click(
      screen.getByRole("button", { name: "Accept clear matches (1 person)" }),
    );
    const table = screen.getByRole("table");
    expect(table.parentElement).toHaveClass("import-checkins--stack");
    const cell = (name: string) =>
      table.querySelector<HTMLElement>(`tbody .import-review__${name}`)!;
    expect(cell("typed")).toHaveTextContent(
      /^What they typed Raj Kumar · 0412 345 679$/,
    );
    expect(cell("suggestion")).toHaveTextContent(
      /^Suggestion SVD-MEL-000001 · Rajesh Kumar Centre: Melbourne\s?Same first name · Same mobile$/,
    );
    expect(cell("count")).toHaveTextContent(/^Check-ins 40 check-ins$/);
    for (const [name, label] of [
      ["typed", "What they typed"],
      ["suggestion", "Suggestion"],
      ["count", "Check-ins"],
    ]) {
      expect(within(cell(name)).getByText(label)).toHaveClass(
        "import-checkins__label",
      );
    }
  });

  it("sends only the ticked people", async () => {
    previewReturns(ITEMS);
    const onActed = vi.fn();
    applyMutate.mockImplementation((_body, options) =>
      options.onSuccess({ action_id: "x", matched: 41, skipped: [] }),
    );
    render(<AcceptClearReview bulkPeople={3} onActed={onActed} />);
    await userEvent.click(
      screen.getByRole("button", { name: "Accept clear matches (3 people)" }),
    );
    await userEvent.click(
      screen.getByRole("checkbox", { name: "Match Asha Kumar to Asha Kumar" }),
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Match 2 people (41 check-ins)" }),
    );
    expect(applyMutate.mock.calls[0][0]).toEqual({
      items: [ITEMS[0], ITEMS[2]],
    });
    expect(onActed).toHaveBeenCalledWith({
      action_id: "x",
      matched: 41,
      skipped: [],
    });
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("uses the singular for one person and one check-in", async () => {
    previewReturns([ITEMS[2]]);
    render(<AcceptClearReview bulkPeople={1} onActed={vi.fn()} />);
    await userEvent.click(
      screen.getByRole("button", { name: "Accept clear matches (1 person)" }),
    );
    expect(
      screen.getByRole("button", { name: "Match 1 person (1 check-in)" }),
    ).toBeInTheDocument();
  });
});

describe("AcceptClearReview placement and reference", () => {
  it("opens the panel after the whole row of buttons", async () => {
    previewReturns([ITEMS[0]]);
    render(<AcceptClearReview bulkPeople={1} onActed={vi.fn()} />);
    await userEvent.click(
      screen.getByRole("button", { name: "Accept clear matches (1 person)" }),
    );
    const row = screen.getByTestId("row");
    const panel = screen.getByRole("heading", {
      name: "Accept clear matches",
    }).parentElement!;
    expect(row.contains(panel)).toBe(false);
    expect(
      row.compareDocumentPosition(panel) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("leaves the reference out when the sevadar has none", async () => {
    previewReturns([{ ...ITEMS[0], human_ref: null }]);
    render(<AcceptClearReview bulkPeople={1} onActed={vi.fn()} />);
    await userEvent.click(
      screen.getByRole("button", { name: "Accept clear matches (1 person)" }),
    );
    expect(screen.getByText("Rajesh Kumar")).toBeInTheDocument();
    expect(screen.queryByText(/SVD-/)).toBeNull();
  });
});

describe("AcceptClearReview centre", () => {
  it("names the centre of every suggestion", async () => {
    previewReturns([{ ...ITEMS[0], centre_name: "Sydney" }, ITEMS[1]]);
    render(<AcceptClearReview bulkPeople={2} onActed={vi.fn()} />);
    await userEvent.click(
      screen.getByRole("button", { name: "Accept clear matches (2 people)" }),
    );
    expect(screen.getAllByText("Centre: Sydney")).toHaveLength(1);
    expect(screen.getAllByText("Centre: Melbourne")).toHaveLength(1);
  });
});
