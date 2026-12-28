import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { PersonGroup } from "./import-copy";
import { PersonCard } from "./person-card";

const matchMutate = vi.fn();
const tagMutate = vi.fn();
let perms = new Set([
  "attendance_import.read",
  "attendance_import.match",
  "attendance_import.delete",
]);
let checkIns: Array<Record<string, unknown>> = [];
let searchResults: Array<Record<string, unknown>> = [];

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    user: { database_centre_id: "c-db" },
    isLoading: false,
    can: (p: string | string[]) => [p].flat().some((x) => perms.has(x)),
    canInCentre: (p: string | string[]) => [p].flat().some((x) => perms.has(x)),
  }),
}));

vi.mock("@/lib/attendance-intake-api", () => ({
  useMatchPerson: () => ({ mutate: matchMutate, isPending: false }),
  useDeleteRecords: () => ({ mutate: vi.fn(), isPending: false }),
  useBulkDelete: () => ({ mutate: vi.fn(), isPending: false }),
  useTagRecords: () => ({ mutate: tagMutate, isPending: false }),
  SEVADAR_SEARCH_MIN_CHARS: 2,
  useSevadarSearch: () => ({
    data: { items: searchResults, more: false },
    isFetching: false,
    isError: false,
  }),
  useImportRecords: () => ({
    data: checkIns,
    isLoading: false,
    isError: false,
    hasNextPage: false,
    isFetchingNextPage: false,
    fetchNextPage: vi.fn(),
  }),
}));

afterEach(() => {
  cleanup();
  matchMutate.mockReset();
  tagMutate.mockReset();
  perms = new Set([
    "attendance_import.read",
    "attendance_import.match",
    "attendance_import.delete",
  ]);
  checkIns = [];
  searchResults = [];
});

function candidate(
  id: string,
  name: string,
  status: string,
  signals: string[],
): PersonGroup["candidates"][number] {
  return {
    target_id: id,
    human_ref: `SVD-MEL-00000${id.slice(2)}`,
    display_name: name,
    status,
    mobile: "0412 345 678",
    email: `${id}@example.com`,
    signals,
    photo_url: null,
    centre_name: "Melbourne",
    profile_viewable: true,
  };
}

function makePerson(overrides: Partial<PersonGroup> = {}): PersonGroup {
  return {
    person_key: "pk-1",
    first_name: "Rajes",
    last_name: "Kumar",
    mobile: "0412 345 678",
    email: "raj@example.com",
    corrected: { first_name: "Rajesh" },
    visitor_statuses: ["SEVADAR"],
    company_names: ["Acme Builders"],
    row_count: 47,
    tagged_count: 0,
    warning_count: 0,
    first_event_time: "2022-03-04T22:04:00",
    last_event_time: "2024-06-18T01:00:00",
    rows: Array.from({ length: 47 }, (_, i) => ({
      record_id: `r${i}`,
      row_version: 1,
    })),
    candidates: [
      candidate("s-1", "Rajesh Kumar", "Active", [
        "mobile_exact",
        "last_name_exact",
        "first_name_similar:0.86",
        "full_name_similar:0.93",
      ]),
      candidate("s-2", "Asha Kumar", "On Break", [
        "mobile_exact",
        "last_name_exact",
      ]),
      candidate("s-3", "Ravi Kumar", "Blocked", ["last_name_exact"]),
      candidate("s-4", "R Kumar", "Active", ["full_name_similar"]),
      candidate("s-5", "Raj Kumari", "Active", ["first_name_similar"]),
    ],
    earlier_matches: [],
    clear: false,
    bulk_acceptable: false,
    ...overrides,
  };
}

function renderCard(person = makePerson()) {
  return render(
    <PersonCard
      person={person}
      position={12}
      total={3848}
      onSkip={vi.fn()}
      onActed={vi.fn()}
    />,
  );
}

describe("PersonCard", () => {
  it("asks who this is and counts the person", () => {
    renderCard();
    expect(
      screen.getByRole("heading", { name: "Who is this?" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Person 12 of 3,848")).toBeInTheDocument();
  });

  it("shows what they typed with the old error file correction", () => {
    renderCard();
    const typed = within(
      screen.getByRole("region", { name: "What they typed" }),
    );
    expect(typed.getByText("Rajes")).toBeInTheDocument();
    expect(typed.getByText("Kumar")).toBeInTheDocument();
    expect(typed.getByText("0412 345 678")).toBeInTheDocument();
    expect(typed.getByText("raj@example.com")).toBeInTheDocument();
    expect(typed.getByText("SEVADAR")).toBeInTheDocument();
    expect(typed.getByText("Acme Builders")).toBeInTheDocument();
    expect(
      typed.getByText("Corrected in the old error file: Rajesh"),
    ).toBeInTheDocument();
  });

  it("states the check-in count and date range", () => {
    renderCard();
    expect(
      screen.getByText("47 check-ins, 05 Mar 2022 to 18 Jun 2024"),
    ).toBeInTheDocument();
  });

  it("says when likely contractor check-ins are included", () => {
    renderCard(makePerson({ tagged_count: 3 }));
    expect(
      screen.getByText("Includes 3 check-ins marked likely contractor."),
    ).toBeInTheDocument();
  });

  it("shows at most three suggestions until asked for more", async () => {
    renderCard();
    expect(screen.getAllByRole("radio")).toHaveLength(3);
    await userEvent.click(
      screen.getByRole("button", { name: "Show more suggestions" }),
    );
    expect(screen.getAllByRole("radio")).toHaveLength(5);
  });

  it("gives reasons in words and never shows a score", () => {
    const { container } = renderCard();
    const first = screen.getAllByRole("radio")[0].closest("label")!;
    expect(first).toHaveTextContent(
      "Same last name · Similar name · Same mobile",
    );
    expect(container.textContent).not.toMatch(/%/);
    expect(container.textContent).not.toMatch(/\d\.\d/);
    const reasons = [...container.querySelectorAll(".import-choice__reasons")];
    expect(reasons.map((node) => node.textContent)).toEqual([
      "Same last name · Similar name · Same mobile",
      "Same last name · Same mobile",
      "Same last name",
    ]);
    // Only the contact line and the key cap may hold digits: no bare score either.
    for (const label of screen
      .getAllByRole("radio")
      .map((r) => r.closest("label")!)) {
      // The sevadar reference is an identifier, not a score.
      const ref = label.querySelector(".import-choice__ref")!.textContent!;
      const name = label
        .querySelector(".import-choice__name")!
        .textContent!.replace(ref, "");
      const why = label.querySelector(".import-choice__reasons")!.textContent;
      expect(`${name} ${why}`).not.toMatch(/\d/);
    }
  });

  it("keeps the match button disabled until a choice is made", async () => {
    renderCard();
    const button = screen.getByRole("button", {
      name: "Match all 47 check-ins",
    });
    expect(button).toBeDisabled();
    await userEvent.click(screen.getAllByRole("radio")[0]);
    expect(
      screen.getByRole("button", {
        name: "Match all 47 check-ins to Rajesh Kumar",
      }),
    ).toBeEnabled();
  });

  it("names a single check-in match", () => {
    renderCard(
      makePerson({
        row_count: 1,
        rows: [{ record_id: "r0", row_version: 1 }],
        clear: true,
      }),
    );
    expect(
      screen.getByRole("button", {
        name: "Match this check-in to Rajesh Kumar",
      }),
    ).toBeEnabled();
  });

  it("pre-selects a clear suggestion", () => {
    renderCard(makePerson({ clear: true }));
    expect(screen.getAllByRole("radio")[0]).toBeChecked();
    expect(
      screen.getByRole("button", {
        name: "Match all 47 check-ins to Rajesh Kumar",
      }),
    ).toBeEnabled();
  });

  it("explains a non-Active choice beside the match button", async () => {
    renderCard();
    await userEvent.click(screen.getAllByRole("radio")[1]);
    expect(
      screen.getByText(
        "Asha Kumar is On Break. Attendance will still be added to their record.",
      ),
    ).toBeInTheDocument();
    const second = screen.getAllByRole("radio")[1].closest("label")!;
    expect(within(second).getByText("On Break")).toBeInTheDocument();
  });

  it("chooses with number keys and matches with Enter", () => {
    renderCard();
    fireEvent.keyDown(document.body, { key: "2" });
    expect(screen.getAllByRole("radio")[1]).toBeChecked();
    fireEvent.keyDown(document.body, { key: "Enter" });
    expect(matchMutate).toHaveBeenCalledTimes(1);
    expect(matchMutate.mock.calls[0][0]).toEqual({
      person_key: "pk-1",
      target_id: "s-2",
      rows: makePerson().rows,
    });
  });

  it("offers the other actions in plain words", () => {
    renderCard();
    for (const name of [
      "Find someone else",
      "Skip for now",
      "Delete check-ins",
    ]) {
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
    }
  });

  it("shows no action buttons to a user who cannot match", () => {
    perms = new Set(["attendance_import.read"]);
    renderCard(makePerson({ clear: true }));
    expect(screen.queryByRole("radio")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Match/ })).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Find someone else" }),
    ).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Delete check-ins" }),
    ).toBeNull();
    expect(screen.getByText("Rajesh Kumar")).toBeInTheDocument();
  });

  it("offers Find a sevadar and no match button with no suggestion", () => {
    renderCard(makePerson({ candidates: [] }));
    expect(
      screen.getByText(
        "No suggestions. Use “Find a sevadar” to search all sevadars by name or mobile.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Match/ })).toBeNull();
    expect(
      screen.getByRole("button", { name: "Find a sevadar" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Find someone else" }),
    ).toBeNull();
  });

  it("shows the match button once a sevadar is found", async () => {
    searchResults = [
      {
        target_id: "s-9",
        human_ref: "SVD-MEL-000009",
        display_name: "Rohan Mehta",
        status: "Active",
        mobile: null,
        email: null,
        signals: [],
        profile_viewable: true,
      },
    ];
    renderCard(makePerson({ candidates: [] }));
    await userEvent.click(
      screen.getByRole("button", { name: "Find a sevadar" }),
    );
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Rohan",
    );
    await userEvent.click(
      screen.getByRole("button", { name: /^SVD-MEL-000009 · Rohan Mehta/ }),
    );
    expect(
      screen.getByRole("button", {
        name: "Match all 47 check-ins to Rohan Mehta",
      }),
    ).toBeEnabled();
    expect(
      screen.getByRole("button", { name: "Find someone else" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Find a sevadar" })).toBeNull();
  });

  it("lists every check-in with its status and warnings in words", async () => {
    checkIns = [
      {
        id: "r1",
        state: "SUGGESTIONS_READY",
        event_time: "2026-04-04T15:30:00",
        event_end_time: null,
        validation_warnings: ["ambiguous_dst_checkin"],
        likely_contractor: false,
        matched_sevadar: null,
        delete_reason: null,
      },
      {
        id: "r2",
        state: "ALREADY_RECORDED",
        event_time: "2022-03-04T22:04:00",
        event_end_time: null,
        validation_warnings: [],
        likely_contractor: false,
        matched_sevadar: {
          id: "s-1",
          display_name: "Rajesh Kumar",
          status: "Active",
        },
        delete_reason: null,
      },
    ];
    renderCard();
    await userEvent.click(screen.getByRole("button", { name: "See all" }));
    expect(
      screen.getByText(
        "Time falls in the hour repeated when daylight saving ended. SIMS used the first 02:30 am.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Already in SIMS: Rajesh Kumar already has this check-in (05 Mar 2022, 09:04 am). Nothing was added.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("To review")).toBeInTheDocument();
  });
});

describe("PersonCard profile links", () => {
  const PROFILE = /^View .+'s profile \(opens in a new tab\)$/;

  it("links each suggestion to the sevadar's profile in a new tab", () => {
    perms.add("sevadar.read");
    renderCard();
    const links = screen.getAllByRole("link", { name: PROFILE });
    expect(links).toHaveLength(3);
    const link = screen.getByRole("link", {
      name: "View Rajesh Kumar's profile (opens in a new tab)",
    });
    expect(link).toHaveTextContent("View profile");
    expect(link).toHaveAttribute("href", "/sevadars/s-1");
    expect(link).toHaveAttribute("target", "_blank");
    // The radio keeps the suggestion's own name; the link is not part of it.
    expect(
      screen.getByRole("radio", {
        name: (name) =>
          name.includes("Rajesh Kumar") && !name.includes("profile"),
      }),
    ).toBeInTheDocument();
  });

  it("keeps the chosen suggestion when a profile link is clicked", () => {
    perms.add("sevadar.read");
    renderCard(makePerson({ clear: true }));
    const [first, second] = screen.getAllByRole("radio");
    expect(first).toBeChecked();
    // A real click: user-event clicks a label's radio for any click inside
    // the label, which browsers do not do for a link.
    fireEvent.click(
      screen.getByRole("link", {
        name: "View Asha Kumar's profile (opens in a new tab)",
      }),
    );
    expect(first).toBeChecked();
    expect(second).not.toBeChecked();
    expect(
      screen.getByRole("button", {
        name: "Match all 47 check-ins to Rajesh Kumar",
      }),
    ).toBeEnabled();
  });

  it("links the results of Find someone else", async () => {
    perms.add("sevadar.read");
    searchResults = [
      {
        target_id: "s-9",
        human_ref: "SVD-MEL-000009",
        display_name: "Rohan Mehta",
        status: "On Break",
        mobile: null,
        email: null,
        signals: [],
        profile_viewable: true,
      },
    ];
    renderCard();
    await userEvent.click(
      screen.getByRole("button", { name: "Find someone else" }),
    );
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Rohan",
    );
    expect(
      screen.getByRole("link", {
        name: "View Rohan Mehta's profile (opens in a new tab)",
      }),
    ).toHaveAttribute("href", "/sevadars/s-9");
  });

  it("shows the links in the read-only view too", () => {
    perms = new Set(["attendance_import.read", "sevadar.read"]);
    renderCard();
    expect(screen.queryByRole("radio")).toBeNull();
    expect(screen.getAllByRole("link", { name: PROFILE })).toHaveLength(3);
  });

  it("shows no profile link without the sevadar read permission", async () => {
    searchResults = [
      {
        target_id: "s-9",
        human_ref: "SVD-MEL-000009",
        display_name: "Rohan Mehta",
        status: "On Break",
        mobile: null,
        email: null,
        signals: [],
        profile_viewable: true,
      },
    ];
    renderCard();
    await userEvent.click(
      screen.getByRole("button", { name: "Find someone else" }),
    );
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Rohan",
    );
    expect(screen.getByRole("button", { name: /Rohan Mehta/ })).toBeVisible();
    expect(screen.queryByRole("link", { name: PROFILE })).toBeNull();
  });
});

/** The name line of a sevadar, reference included ("SVD-MEL-000123 · Rajesh Kumar"). */
function sevadarName(text: string) {
  return (_: string, node: Element | null) =>
    node?.tagName === "STRONG" && node.textContent === text;
}

describe("PersonCard sevadar references", () => {
  it("shows the reference before each suggested name", () => {
    renderCard();
    const names = [
      ...document.querySelectorAll(".import-choice__name strong"),
    ].map((node) => node.textContent);
    expect(names).toEqual([
      "SVD-MEL-000001 · Rajesh Kumar",
      "SVD-MEL-000002 · Asha Kumar",
      "SVD-MEL-000003 · Ravi Kumar",
    ]);
  });

  it("tells two sevadars of the same name apart by reference", () => {
    renderCard(
      makePerson({
        candidates: [
          {
            ...candidate("s-1", "Rajesh Kumar", "Active", ["mobile_exact"]),
            human_ref: "SVD-MEL-000123",
          },
          {
            ...candidate("s-2", "Rajesh Kumar", "Active", ["last_name_exact"]),
            human_ref: "SVD-MEL-000456",
          },
        ],
      }),
    );
    expect(
      screen.getByText(sevadarName("SVD-MEL-000123 · Rajesh Kumar")),
    ).toBeInTheDocument();
    expect(
      screen.getByText(sevadarName("SVD-MEL-000456 · Rajesh Kumar")),
    ).toBeInTheDocument();
  });

  it("shows the reference before each Find someone else result", async () => {
    searchResults = [
      {
        target_id: "s-8",
        human_ref: "SVD-MEL-000008",
        display_name: "Rohan Mehta",
        status: "Active",
        mobile: null,
        email: null,
        signals: [],
      },
      {
        target_id: "s-9",
        human_ref: "SVD-MEL-000009",
        display_name: "Rohan Mehta",
        status: "On Break",
        mobile: null,
        email: null,
        signals: [],
        profile_viewable: true,
      },
    ];
    renderCard();
    await userEvent.click(
      screen.getByRole("button", { name: "Find someone else" }),
    );
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Rohan",
    );
    expect(
      screen.getByText(sevadarName("SVD-MEL-000008 · Rohan Mehta")),
    ).toBeInTheDocument();
    expect(
      screen.getByText(sevadarName("SVD-MEL-000009 · Rohan Mehta")),
    ).toBeInTheDocument();
  });
});

function earlier(
  id: string,
  ref: string,
  name: string,
  count: number,
): PersonGroup["earlier_matches"][number] {
  return {
    target_id: id,
    human_ref: ref,
    display_name: name,
    status: "Active",
    mobile: "0400 111 222",
    email: null,
    count,
    photo_url: null,
    centre_name: "Melbourne",
    profile_viewable: true,
  };
}

const EARLIER = "Earlier check-ins of this person were matched to:";

describe("PersonCard earlier matches", () => {
  it("names the one earlier sevadar and chooses them by default", () => {
    perms.add("sevadar.read");
    renderCard(
      makePerson({
        clear: true,
        candidates: [
          candidate("s-1", "Rajesh Kumar", "Active", ["last_name_exact"]),
        ],
        earlier_matches: [earlier("s-7", "SVD-MEL-000007", "Rajesh Kumar", 12)],
      }),
    );
    const hint = screen.getByRole("list", { name: EARLIER });
    expect(within(hint).getAllByRole("listitem")).toHaveLength(1);
    expect(
      within(hint).getByText("SVD-MEL-000007 · Rajesh Kumar · 0400 111 222"),
    ).toBeInTheDocument();
    expect(
      within(hint).getByRole("link", {
        name: "View Rajesh Kumar's profile (opens in a new tab)",
      }),
    ).toHaveAttribute("href", "/sevadars/s-7");
    // Offered first and chosen ahead of the clear suggestion.
    const [first, second] = screen.getAllByRole("radio");
    expect(first).toBeChecked();
    expect(second).not.toBeChecked();
    const label = first.closest("label")!;
    expect(label).toHaveTextContent("SVD-MEL-000007 · Rajesh Kumar");
    expect(label.querySelector(".import-choice__reasons")).toHaveTextContent(
      /^Matched before$/,
    );
    expect(matchMutate).not.toHaveBeenCalled();
    fireEvent.keyDown(document.body, { key: "Enter" });
    expect(matchMutate.mock.calls[0][0].target_id).toBe("s-7");
  });

  it("marks a suggestion that was matched before and moves it first", () => {
    renderCard(
      makePerson({
        earlier_matches: [earlier("s-2", "SVD-MEL-000002", "Asha Kumar", 3)],
      }),
    );
    const radios = screen.getAllByRole("radio");
    expect(radios).toHaveLength(3);
    expect(radios[0]).toBeChecked();
    const reasons = [...document.querySelectorAll(".import-choice__reasons")];
    expect(reasons.map((node) => node.textContent)).toEqual([
      "Matched before · Same last name · Same mobile",
      "Same last name · Similar name · Same mobile",
      "Same last name",
    ]);
    const tones = [...reasons[0].querySelectorAll(".import-reason")].map(
      (word) => word.getAttribute("data-tone"),
    );
    expect(tones).toEqual(["history", "exact", "exact"]);
    expect(reasons[1].querySelector('[data-tone="similar"]')).toHaveTextContent(
      "Similar name",
    );
    expect(
      screen.getAllByText(sevadarName("SVD-MEL-000002 · Asha Kumar")),
    ).toHaveLength(1);
  });

  it("lists two earlier sevadars and chooses neither", () => {
    renderCard(
      makePerson({
        clear: true,
        earlier_matches: [
          earlier("s-7", "SVD-MEL-000007", "Rajesh Kumar", 12),
          earlier("s-8", "SVD-MEL-000008", "Rajesh Kumar", 2),
        ],
      }),
    );
    const hint = screen.getByRole("list", { name: EARLIER });
    expect(
      within(hint)
        .getAllByRole("listitem")
        .map(
          (item) =>
            item.querySelector(".import-earlier__who > span:last-child")
              ?.textContent,
        ),
    ).toEqual([
      "SVD-MEL-000007 · Rajesh Kumar · 0400 111 222 Centre: Melbourne (no photo)",
      "SVD-MEL-000008 · Rajesh Kumar · 0400 111 222 Centre: Melbourne (no photo)",
    ]);
    expect(within(hint).queryByRole("link")).toBeNull();
    const radios = screen.getAllByRole("radio");
    expect(radios.slice(0, 2).map((radio) => radio.closest("label")!)).toEqual([
      screen
        .getByText(sevadarName("SVD-MEL-000007 · Rajesh Kumar"))
        .closest("label"),
      screen
        .getByText(sevadarName("SVD-MEL-000008 · Rajesh Kumar"))
        .closest("label"),
    ]);
    for (const radio of radios) expect(radio).not.toBeChecked();
    expect(
      screen.getByRole("button", { name: "Match all 47 check-ins" }),
    ).toBeDisabled();
  });

  it("keeps Matched before on an earlier sevadar found by search", async () => {
    searchResults = [
      {
        target_id: "s-7",
        human_ref: "SVD-MEL-000007",
        display_name: "Rajesh Kumar",
        status: "Active",
        mobile: "0400 111 222",
        email: null,
        signals: [],
        profile_viewable: true,
      },
    ];
    renderCard(
      makePerson({
        earlier_matches: [
          earlier("s-7", "SVD-MEL-000007", "Rajesh Kumar", 12),
          earlier("s-8", "SVD-MEL-000008", "Rajesh Kumar", 2),
        ],
      }),
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Find someone else" }),
    );
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Rajesh",
    );
    await userEvent.click(
      screen.getByRole("button", { name: /^SVD-MEL-000007 · Rajesh Kumar/ }),
    );
    const first = screen.getAllByRole("radio")[0];
    expect(first).toBeChecked();
    expect(
      first.closest("label")!.querySelector(".import-choice__reasons"),
    ).toHaveTextContent(/^Matched before$/);
  });

  it("shows no earlier matches line when there are none", () => {
    renderCard(makePerson({ clear: true }));
    expect(screen.queryByText(EARLIER)).toBeNull();
    expect(screen.queryByText("Matched before")).toBeNull();
    expect(screen.getAllByRole("radio")[0]).toBeChecked();
  });

  it("shows the earlier matches in the read-only view too", () => {
    perms = new Set(["attendance_import.read"]);
    renderCard(
      makePerson({
        earlier_matches: [earlier("s-7", "SVD-MEL-000007", "Rajesh Kumar", 12)],
      }),
    );
    expect(screen.getByRole("list", { name: EARLIER })).toBeInTheDocument();
    expect(screen.queryByRole("radio")).toBeNull();
  });
});

describe("PersonCard in the likely-contractor view", () => {
  function renderContractor() {
    return render(
      <PersonCard
        person={makePerson({ tagged_count: 47 })}
        position={1}
        total={3}
        contractor
        onSkip={vi.fn()}
        onActed={vi.fn()}
      />,
    );
  }

  it("adds the contractor action and keeps one delete button", () => {
    renderContractor();
    expect(
      screen.getByRole("button", { name: "Not a contractor: move to review" }),
    ).toBeInTheDocument();
    expect(
      screen
        .getAllByRole("button", { name: /delete/i })
        .map((button) => button.textContent),
    ).toEqual(["Delete check-ins"]);
  });

  it("clears the tag on the person's check-ins", async () => {
    renderContractor();
    await userEvent.click(
      screen.getByRole("button", { name: "Not a contractor: move to review" }),
    );
    const body = tagMutate.mock.calls[0][0];
    expect(body.likely_contractor).toBe(false);
    expect(body.record_ids).toHaveLength(47);
    expect(body.record_ids[0]).toBe("r0");
  });

  it("opens the delete dialog with no reason chosen", async () => {
    renderContractor();
    await userEvent.click(
      screen.getByRole("button", { name: "Delete check-ins" }),
    );
    const reasons = within(screen.getByRole("dialog")).getAllByRole("radio");
    expect(reasons).toHaveLength(5);
    for (const reason of reasons) expect(reason).not.toBeChecked();
  });

  it("hides each contractor action without its permission", () => {
    perms = new Set(["attendance_import.read", "attendance_import.delete"]);
    renderContractor();
    expect(
      screen.queryByRole("button", {
        name: "Not a contractor: move to review",
      }),
    ).toBeNull();
    expect(
      screen.getByRole("button", { name: "Delete check-ins" }),
    ).toBeInTheDocument();
  });

  it("shows no contractor actions in the review view", () => {
    renderCard();
    expect(
      screen.queryByRole("button", {
        name: "Not a contractor: move to review",
      }),
    ).toBeNull();
    expect(
      screen.getByRole("button", { name: "Delete check-ins" }),
    ).toBeInTheDocument();
  });
});

const PHOTO = "/api/v1/files/f-1?variant=thumbnail";

function photoOf(container: HTMLElement | null) {
  return container?.querySelector<HTMLImageElement>(".import-photo img");
}

describe("PersonCard sevadar photos", () => {
  it("shows the photo beside a suggestion and initials when there is none", () => {
    renderCard(
      makePerson({
        candidates: [
          {
            ...candidate("s-1", "Rajesh Kumar", "Active", []),
            photo_url: PHOTO,
          },
          candidate("s-2", "Rajesh Kumar", "Active", []),
        ],
      }),
    );
    const [first, second] = screen
      .getAllByRole("radio")
      .map((radio) => radio.closest("label"));
    expect(photoOf(first)).toHaveAttribute(
      "src",
      expect.stringContaining(PHOTO),
    );
    expect(photoOf(second)).toBeNull();
    expect(second!.querySelector(".import-photo")).toHaveTextContent(
      "No photo",
    );
    // The name comes first; the frame text is hidden and the note comes last.
    expect(screen.getAllByRole("radio")[1]).toHaveAccessibleName(
      /^SVD-MEL-000002 · Rajesh Kumar.*\(no photo\)$/,
    );
    expect(screen.getAllByRole("radio")[0]).not.toHaveAccessibleName(
      /no photo/,
    );
    // The radio is still named by the text alone.
    expect(screen.getAllByRole("radio")[0]).toHaveAccessibleName(
      /^SVD-MEL-000001 · Rajesh Kumar/,
    );
  });

  it("keeps block elements out of labels, spans and buttons", () => {
    const { container } = renderCard(
      makePerson({
        earlier_matches: [earlier("s-7", "SVD-MEL-000007", "Rajesh Kumar", 12)],
      }),
    );
    expect(
      container.querySelectorAll("label div, button div, span div"),
    ).toHaveLength(0);
    expect(container.querySelectorAll(".import-photo")).not.toHaveLength(0);
  });

  it("shows the photo on the earlier-match line", () => {
    renderCard(
      makePerson({
        earlier_matches: [
          {
            ...earlier("s-7", "SVD-MEL-000007", "Rajesh Kumar", 12),
            photo_url: PHOTO,
          },
          earlier("s-8", "SVD-MEL-000008", "Rajesh Kumar", 2),
        ],
      }),
    );
    const [withPhoto, without] = within(
      screen.getByRole("list", { name: EARLIER }),
    ).getAllByRole("listitem");
    expect(photoOf(withPhoto)).toHaveAttribute(
      "src",
      expect.stringContaining(PHOTO),
    );
    expect(photoOf(without)).toBeNull();
    expect(without.querySelector(".import-photo")).toHaveTextContent(
      "No photo",
    );
    expect(within(without).getByText("(no photo)")).toBeInTheDocument();
    expect(within(withPhoto).queryByText("(no photo)")).toBeNull();
  });
});

describe("PersonCard other centre", () => {
  it("names the centre of every suggestion", () => {
    renderCard(
      makePerson({
        candidates: [
          {
            ...candidate("s-1", "Rajesh Kumar", "Active", []),
            centre_name: "Sydney",
          },
          candidate("s-2", "Rajesh Kumar", "Active", []),
        ],
      }),
    );
    const [interstate, local] = screen.getAllByRole("radio");
    expect(interstate.closest("label")).toHaveTextContent("Centre: Sydney");
    expect(local.closest("label")).toHaveTextContent("Centre: Melbourne");
    expect(interstate).toHaveAccessibleName(
      /^SVD-MEL-000001 · Rajesh Kumar.*Centre: Sydney.*\(no photo\)$/,
    );
  });

  it("names the centre on the earlier-match line and on the choice it makes", () => {
    const { container } = renderCard(
      makePerson({
        candidates: [],
        earlier_matches: [
          {
            ...earlier("s-7", "SVD-MEL-000007", "Rajesh Kumar", 12),
            centre_name: "Sydney",
          },
        ],
      }),
    );
    const hint = screen.getByRole("list", { name: EARLIER });
    expect(within(hint).getByText("Centre: Sydney")).toBeInTheDocument();
    expect(screen.getByRole("radio").closest("label")).toHaveTextContent(
      "Centre: Sydney",
    );
    expect(container.querySelectorAll("label div, span div")).toHaveLength(0);
  });
});

describe("PersonCard profile links for another centre", () => {
  it("leaves out the link where the server says the profile cannot be opened", () => {
    perms.add("sevadar.read");
    renderCard(
      makePerson({
        candidates: [
          {
            ...candidate("s-1", "Rajesh Kumar", "Active", []),
            centre_name: "Sydney",
            profile_viewable: false,
          },
          candidate("s-2", "Rajesh Kumar", "Active", []),
        ],
        earlier_matches: [
          {
            ...earlier("s-1", "SVD-MEL-000001", "Rajesh Kumar", 4),
            centre_name: "Sydney",
            profile_viewable: false,
          },
        ],
      }),
    );
    const links = screen.getAllByRole("link", { name: /^View .+ profile/ });
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute("href", "/sevadars/s-2");
  });
});

describe("PersonCard default against contact evidence", () => {
  const e = () => earlier("s-7", "SVD-MEL-000007", "Rajesh Kumar", 12);

  it.each(["mobile_exact", "email_exact"])(
    "chooses nobody when another suggestion has %s and the earlier match has none",
    (signal) => {
      renderCard(
        makePerson({
          clear: true,
          earlier_matches: [e()],
          candidates: [candidate("s-2", "Rajesh Kumar", "Active", [signal])],
        }),
      );
      const radios = screen.getAllByRole("radio");
      expect(radios).toHaveLength(2);
      for (const radio of radios) expect(radio).not.toBeChecked();
    },
  );

  it("chooses the earlier match when it has the same contact signal itself", () => {
    renderCard(
      makePerson({
        clear: true,
        earlier_matches: [e()],
        candidates: [
          candidate("s-7", "Rajesh Kumar", "Active", ["mobile_exact"]),
          candidate("s-2", "Rajesh Kumar", "Active", ["mobile_exact"]),
        ],
      }),
    );
    const [first, second] = screen.getAllByRole("radio");
    expect(first).toBeChecked();
    expect(second).not.toBeChecked();
  });

  it("chooses the earlier match when no other suggestion has contact signals", () => {
    renderCard(
      makePerson({
        clear: true,
        earlier_matches: [e()],
        candidates: [
          candidate("s-2", "Rajesh Kumar", "Active", ["last_name_exact"]),
        ],
      }),
    );
    expect(screen.getAllByRole("radio")[0]).toBeChecked();
  });
});

describe("PersonCard missing contact details", () => {
  it("marks a missing mobile or email and leaves other missing values plain", async () => {
    searchResults = [
      {
        target_id: "s-8",
        human_ref: "SVD-MEL-000008",
        display_name: "Rohan Mehta",
        status: "Active",
        mobile: null,
        email: null,
        signals: [],
      },
    ];
    const { container } = renderCard(
      makePerson({
        mobile: null,
        email: null,
        company_names: [],
        candidates: [
          {
            ...candidate("s-1", "Rajesh Kumar", "Active", ["last_name_exact"]),
            mobile: null,
            email: null,
          },
        ],
      }),
    );
    const typed = (label: string) =>
      [...container.querySelectorAll(".import-typed__row")].find(
        (row) => row.querySelector("dt")?.textContent === label,
      )!;
    expect(typed("Mobile").querySelector(".import-missing")).toHaveTextContent(
      "Not supplied",
    );
    expect(typed("Email").querySelector(".import-missing")).toHaveTextContent(
      "Not supplied",
    );
    expect(typed("Company name").querySelector(".import-missing")).toBeNull();
    expect(
      container.querySelector(".import-choice__contact .import-missing"),
    ).toHaveTextContent("No mobile or email");

    await userEvent.click(
      screen.getByRole("button", { name: "Find someone else" }),
    );
    await userEvent.type(
      screen.getByLabelText("Search all sevadars by name or mobile"),
      "Rohan",
    );
    expect(
      container.querySelector(".import-find__text .import-missing"),
    ).toHaveTextContent("No mobile or email");
  });
});
