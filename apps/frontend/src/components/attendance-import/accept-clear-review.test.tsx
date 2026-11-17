import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AcceptClearItem } from "@/lib/attendance-intake-api";
import { AcceptClearReview } from "./accept-clear-review";

let perms = new Set(["attendance_import.read", "attendance_import.bulk"]);
const previewMutate = vi.fn();
const applyMutate = vi.fn();

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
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
    display_name: sevadar,
    first_name: first,
    last_name: "Kumar",
    mobile: "0412 345 679",
    signals: ["mobile_exact", "first_name_exact"],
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
    render(
      <AcceptClearReview centreId="c-1" bulkPeople={0} onActed={vi.fn()} />,
    );
    expect(screen.queryByRole("button", { name: /Accept clear/ })).toBeNull();
  });

  it("is hidden without the bulk permission", () => {
    perms = new Set(["attendance_import.read", "attendance_import.match"]);
    render(
      <AcceptClearReview centreId="c-1" bulkPeople={312} onActed={vi.fn()} />,
    );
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
    render(
      <AcceptClearReview centreId="c-1" bulkPeople={312} onActed={vi.fn()} />,
    );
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
    render(
      <AcceptClearReview centreId="c-1" bulkPeople={3} onActed={vi.fn()} />,
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Accept clear matches (3 people)" }),
    );
    expect(previewMutate).toHaveBeenCalledWith(
      { centre_id: "c-1" },
      expect.anything(),
    );
    const boxes = screen.getAllByRole("checkbox");
    expect(boxes).toHaveLength(3);
    for (const box of boxes) expect(box).toBeChecked();
    expect(screen.getByText("Raj Kumar · 0412 345 679")).toBeInTheDocument();
    expect(screen.getByText("Rajesh Kumar")).toBeInTheDocument();
    expect(
      screen.getAllByText("Same mobile · Same first name")[0],
    ).toBeInTheDocument();
    expect(screen.getByText("40 check-ins")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Match 3 people (43 check-ins)" }),
    ).toBeInTheDocument();
  });

  it("sends only the ticked people", async () => {
    previewReturns(ITEMS);
    const onActed = vi.fn();
    applyMutate.mockImplementation((_body, options) =>
      options.onSuccess({ action_id: "x", matched: 41, skipped: [] }),
    );
    render(
      <AcceptClearReview centreId="c-1" bulkPeople={3} onActed={onActed} />,
    );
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
      centre_id: "c-1",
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
    render(
      <AcceptClearReview centreId="c-1" bulkPeople={1} onActed={vi.fn()} />,
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Accept clear matches (1 person)" }),
    );
    expect(
      screen.getByRole("button", { name: "Match 1 person (1 check-in)" }),
    ).toBeInTheDocument();
  });
});
