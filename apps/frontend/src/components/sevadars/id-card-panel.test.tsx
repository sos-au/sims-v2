import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CardHistory, IdCardRead } from "@/lib/api-types";
import { IdCardPanel } from "./id-card-panel";

const useAllIdCards = vi.fn();
const useCardHistory = vi.fn();
const useIdCardQrImage = vi.fn();
const bulkMutate = vi.fn();
const success = vi.fn();
const reinstateMutate = vi.fn();
const issueNewMutate = vi.fn();
const resetMutate = vi.fn();
const undoMutate = vi.fn();
const commentMutate = vi.fn();
let permissions = new Set<string>();
// Permissions held at one centre only; a centre not listed falls back to `permissions`.
let byCentre: Record<string, Set<string>> = {};

vi.mock("@/lib/id-cards-api", () => ({
  useAllIdCards: (...args: unknown[]) => useAllIdCards(...args),
  useCardHistory: (...args: unknown[]) => useCardHistory(...args),
  useIdCardQrImage: (...args: unknown[]) => useIdCardQrImage(...args),
  useBulkTransitionIdCards: () => ({
    mutateAsync: bulkMutate,
    isPending: false,
  }),
  useReinstateCard: () => ({ mutateAsync: reinstateMutate, isPending: false }),
  useAddCardComments: () => ({ mutateAsync: commentMutate, isPending: false }),
  useIssueNewCard: () => ({ mutateAsync: issueNewMutate, isPending: false }),
}));

vi.mock("@/lib/people-api", () => ({
  useResetQrCode: () => ({ mutateAsync: resetMutate, isPending: false }),
  useUndoQrReset: () => ({ mutateAsync: undoMutate, isPending: false }),
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    can: (perm: string) => permissions.has(perm),
    canInCentre: (perm: string, centreId: string | null | undefined) =>
      ((centreId && byCentre[centreId]) || permissions).has(perm),
  }),
}));

vi.mock("@/lib/feedback", () => ({
  feedback: { success: (...a: unknown[]) => success(...a) },
}));

vi.mock("@/lib/api", () => ({
  default: {},
  fileUrl: (path: string | null | undefined) => path ?? undefined,
}));

const ALL_PERMISSIONS = [
  "id_cards.read",
  "id_cards.revoke",
  "qr_credential.reset",
];
const ZERO = {
  printed: 0,
  reprinted: 0,
  qr_reset: 0,
  revoked: 0,
  reinstated: 0,
  new_card_issued: 0,
};
const REINSTATE_BLOCKED =
  "Reinstate card cannot be completed because Jane Smith's card (card 336914) was revoked before SIMS recorded its earlier status. Choose Issue new card instead.";
const RESET_BLOCKED =
  "Reset QR code cannot be completed because Jane Smith (card 336914) is Revoked. Choose Reinstate card or Issue new card instead.";
const UNDO_BLOCKED =
  "Undo QR reset cannot be completed because Jane Smith has no earlier QR code to turn back on. Use Reset QR code if the card needs a new code.";

function card(overrides: Partial<IdCardRead> = {}): IdCardRead {
  return {
    id: "row-1",
    card_id: "336914",
    centre_id: "centre-1",
    sevadar_id: "sev-1",
    sevadar_first_name: "Jane",
    sevadar_last_name: "Smith",
    status: "DRAFT",
    issued_at: "2026-10-01T00:00:00Z",
    can_reinstate: false,
    can_issue_new: false,
    reinstate_blocked_reason: null,
    issue_new_blocked_reason: null,
    printed_before: false,
    download_format: null,
    replaced_by_id: null,
    replaces_id: null,
    ...overrides,
  };
}

function history(overrides: Partial<CardHistory> = {}): CardHistory {
  return {
    time_zone: "Australia/Melbourne",
    counts: ZERO,
    items: [],
    reset_qr_blocked_reason: null,
    undo_qr_reset_blocked_reason: null,
    last_used_at: null,
    card_face: {
      sos_label: "SOS",
      centre_name: "Melbourne",
      return_address: [
        "If lost/found, please return to:",
        "1 Main Street",
        "Carlton VIC 3053",
      ],
    },
    ...overrides,
  };
}

function setData(cards: IdCardRead[], data: CardHistory = history()) {
  useIdCardQrImage.mockReturnValue({
    data: undefined,
    isLoading: false,
    isError: false,
    error: null,
  });
  bulkMutate.mockResolvedValue({ items: [] });
  useAllIdCards.mockReturnValue({
    data: cards,
    isLoading: false,
    isError: false,
  });
  useCardHistory.mockReturnValue({
    data,
    isLoading: false,
    isError: false,
    error: null,
  });
}

function renderPanel(cardId: string | null = "336914") {
  render(
    <IdCardPanel
      s={{
        id: "sev-1",
        card_id: cardId,
        centre_id: "centre-1",
        photo_url: null,
      }}
      name="Jane Smith"
    />,
  );
}

const REVOKED_ITEM: CardHistory["items"][number] = {
  occurred_at: "2026-10-12T03:14:00Z",
  event_type: "REVOKED",
  actor_name: "Ravi Kumar",
  reason: "Moved overseas",
  reason_code: null,
  print_format: null,
  same_qr_code: null,
  card_status: "REVOKED",
};

describe("IdCardPanel", () => {
  beforeEach(() => {
    permissions = new Set(ALL_PERMISSIONS);
    byCentre = {};
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("shows card id without issue button", () => {
    setData([card()]);
    renderPanel();
    expect(
      within(screen.getByRole("figure", { name: "Back" })).getByText("336914"),
    ).toBeInTheDocument();
    expect(detailValue("Card ID")).toBe("336914");
    expect(screen.getByText("Not printed yet")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /issue id card/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/SIMS v1 card ID/)).not.toBeInTheDocument();
  });

  it("says no card ID yet for a sevadar without one", () => {
    setData([]);
    renderPanel(null);
    expect(screen.getByText("No card ID yet")).toBeInTheDocument();
  });

  it("revoked card shows flag and both actions", async () => {
    const user = userEvent.setup({ delay: null });
    setData(
      [card({ status: "REVOKED", can_reinstate: true, can_issue_new: true })],
      history({ items: [REVOKED_ITEM], counts: { ...ZERO, revoked: 1 } }),
    );
    renderPanel();

    const flag = screen.getByRole("region", { name: "Card revoked" });
    expect(flag).toHaveTextContent(
      "Revoked by Ravi Kumar on 12 Oct 2026, 02:14 pm.",
    );
    expect(flag).toHaveTextContent("Reason: Moved overseas");
    const reinstate = within(flag).getByRole("button", {
      name: "Reinstate card",
    });
    const issueNew = within(flag).getByRole("button", {
      name: "Issue new card",
    });
    expect(reinstate).not.toHaveAttribute("aria-disabled");
    expect(issueNew).not.toHaveAttribute("aria-disabled");

    await user.click(reinstate);
    expect(
      await screen.findByRole("heading", {
        name: "Reinstate Jane Smith's card?",
      }),
    ).toBeInTheDocument();
  });

  it("old revoke greys reinstate card with the server reason and keeps issue new card", async () => {
    const user = userEvent.setup({ delay: null });
    setData(
      [
        card({
          status: "REVOKED",
          can_issue_new: true,
          reinstate_blocked_reason: REINSTATE_BLOCKED,
        }),
      ],
      history(),
    );
    renderPanel();

    const flag = screen.getByRole("region", { name: "Card revoked" });
    const reinstate = within(flag).getByRole("button", {
      name: "Reinstate card",
    });
    expect(reinstate).toHaveAttribute("aria-disabled", "true");
    expect(reinstate).not.toBeDisabled();
    expect(screen.queryByText(REINSTATE_BLOCKED)).not.toBeInTheDocument();

    reinstate.focus();
    await user.keyboard("{Enter}");
    const reason = await screen.findByText(REINSTATE_BLOCKED);
    expect(reason.closest("[role='status']")).toHaveAttribute(
      "aria-live",
      "polite",
    );
    expect(reinstate).toHaveAccessibleDescription(REINSTATE_BLOCKED);
    expect(reinstateMutate).not.toHaveBeenCalled();
    expect(
      screen.queryByRole("heading", { name: "Reinstate Jane Smith's card?" }),
    ).not.toBeInTheDocument();

    const issueNew = within(flag).getByRole("button", {
      name: "Issue new card",
    });
    expect(issueNew).not.toHaveAttribute("aria-disabled");
    await user.click(issueNew);
    expect(
      await screen.findByRole("heading", {
        name: "Issue a new card for Jane Smith?",
      }),
    ).toBeInTheDocument();
  });

  it("history renders plain rows in centre time zone", () => {
    setData(
      [card({ status: "PRINTED" })],
      history({
        counts: { ...ZERO, printed: 1, reprinted: 2, qr_reset: 1 },
        items: [
          {
            occurred_at: "2026-10-12T03:14:00Z",
            event_type: "MARKED_PRINTED",
            actor_name: "Jane Smith",
            print_format: "PDF",
            same_qr_code: null,
            reason_code: null,
            reason: null,
            card_status: "PRINTED",
          },
        ],
      }),
    );
    renderPanel();

    expect(
      screen.getByText(
        "Printed 1 time. Reprinted 2 times. QR code reset 1 time.",
      ),
    ).toBeInTheDocument();
    const rows = within(
      screen.getByRole("list", { name: "Card history" }),
    ).getAllByRole("listitem");
    expect(rows.map((row) => row.textContent)).toEqual([
      "12 Oct 2026, 02:14 pm. Printed (PDF) by Jane Smith.",
    ]);
  });

  it("says the card is not printed yet when nothing happened", () => {
    setData([card()], history());
    renderPanel();
    expect(
      screen.getByText("This card has not been printed yet."),
    ).toBeInTheDocument();
  });

  it("actions hidden without permission", () => {
    permissions = new Set(["id_cards.read"]);
    setData(
      [card({ status: "REVOKED", can_reinstate: true, can_issue_new: true })],
      history({ items: [REVOKED_ITEM] }),
    );
    renderPanel();

    expect(
      screen.getByRole("region", { name: "Card revoked" }),
    ).toBeInTheDocument();
    for (const name of [
      "Reinstate card",
      "Issue new card",
      "Reset QR code",
      "Undo QR reset",
    ]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });

  it("greys reset and undo with the server reasons and calls nothing", async () => {
    const user = userEvent.setup({ delay: null });
    setData(
      [card({ status: "REVOKED" })],
      history({
        reset_qr_blocked_reason: RESET_BLOCKED,
        undo_qr_reset_blocked_reason: UNDO_BLOCKED,
      }),
    );
    renderPanel();

    const reset = screen.getByRole("button", { name: "Reset QR code" });
    const undo = screen.getByRole("button", { name: "Undo QR reset" });
    expect(reset).toHaveAttribute("aria-disabled", "true");
    expect(undo).toHaveAttribute("aria-disabled", "true");

    await user.click(reset);
    await user.click(undo);
    expect(screen.getByText(RESET_BLOCKED)).toBeInTheDocument();
    expect(screen.getByText(UNDO_BLOCKED)).toBeInTheDocument();
    expect(resetMutate).not.toHaveBeenCalled();
    expect(undoMutate).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("opens the reset popup and the undo warning when allowed", async () => {
    const user = userEvent.setup({ delay: null });
    setData([card({ status: "PRINTED" })], history());
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Reset QR code" }));
    expect(
      await screen.findByRole("heading", {
        name: "Reset the QR code for Jane Smith?",
      }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    await user.click(screen.getByRole("button", { name: "Undo QR reset" }));
    expect(
      await screen.findByText(/The new card was already printed\./),
    ).toBeInTheDocument();
  });
});

describe("IdCardPanel edge cases", () => {
  beforeEach(() => {
    permissions = new Set(ALL_PERMISSIONS);
    byCentre = {};
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("decides the revoked flag from the newest card only", () => {
    setData(
      [
        card({
          id: "row-2",
          status: "LOST",
          issued_at: "2026-10-20T00:00:00Z",
        }),
        card({ id: "row-1", status: "REVOKED", can_issue_new: true }),
      ],
      history({ items: [REVOKED_ITEM] }),
    );
    renderPanel();
    expect(
      screen.queryByRole("region", { name: "Card revoked" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Reinstate card" }),
    ).not.toBeInTheDocument();
  });

  it("keeps the flag on a revoked card when an undone reset left a newer cancelled row", () => {
    setData(
      [
        card({
          id: "row-2",
          status: "CANCELLED",
          issued_at: "2026-10-20T00:00:00Z",
        }),
        card({ id: "row-1", status: "REVOKED", can_issue_new: true }),
      ],
      history({ items: [REVOKED_ITEM] }),
    );
    renderPanel();
    expect(
      screen.getByRole("region", { name: "Card revoked" }),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Revoked").length).toBeGreaterThan(0);
    expect(screen.queryByText("Cancelled")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: "View card details" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "ID Cards" })).toHaveAttribute(
      "href",
      "/id-cards",
    );
  });

  it("hides card actions when the role allows them only at another centre", () => {
    byCentre = { "centre-1": new Set(["id_cards.read"]) };
    setData(
      [card({ status: "REVOKED", can_reinstate: true, can_issue_new: true })],
      history({ items: [REVOKED_ITEM] }),
    );
    renderPanel();
    expect(
      screen.getByRole("region", { name: "Card revoked" }),
    ).toBeInTheDocument();
    for (const name of [
      "Reinstate card",
      "Issue new card",
      "Reset QR code",
      "Undo QR reset",
    ]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });

  it("keeps reset and undo inert while the card details load", async () => {
    const user = userEvent.setup({ delay: null });
    setData([card({ status: "PRINTED" })]);
    useCardHistory.mockReturnValue({
      data: undefined,
      isLoading: true,
      isError: false,
      error: null,
    });
    renderPanel();

    const reset = screen.getByRole("button", { name: "Reset QR code" });
    const undo = screen.getByRole("button", { name: "Undo QR reset" });
    expect(reset).toHaveAttribute("aria-disabled", "true");
    expect(undo).toHaveAttribute("aria-disabled", "true");
    await user.click(reset);
    await user.click(undo);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getAllByText("Loading card details.")).toHaveLength(2);
  });

  it("lets the server decide when the user cannot read ID cards", async () => {
    const user = userEvent.setup({ delay: null });
    permissions = new Set(["qr_credential.reset"]);
    useAllIdCards.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: false,
    });
    useCardHistory.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: false,
      error: null,
    });
    renderPanel();

    const reset = screen.getByRole("button", { name: "Reset QR code" });
    expect(reset).not.toHaveAttribute("aria-disabled");
    await user.click(reset);
    expect(
      await screen.findByRole("heading", {
        name: "Reset the QR code for Jane Smith?",
      }),
    ).toBeInTheDocument();
  });
});

const STEP_NAMES = ["Mark printed", "Given to sevadar", "Revoke card"];
const WRITE_AND_REVOKE = [...ALL_PERMISSIONS, "id_cards.write"];
const NOT_ACTIVE =
  "Mark printed cannot be completed because Jane Smith (card 336914) is not Active. Change Jane Smith's status to Active on the profile, then try again.";

function stepButtons() {
  return screen
    .queryAllByRole("button")
    .map((button) => button.textContent?.trim() ?? "")
    .filter((name) => STEP_NAMES.includes(name));
}

describe("IdCardPanel single-card steps", () => {
  beforeEach(() => {
    permissions = new Set(WRITE_AND_REVOKE);
    byCentre = {};
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it.each([
    ["DRAFT", ["Mark printed", "Revoke card"]],
    ["PRINTED", ["Given to sevadar", "Revoke card"]],
    ["ACTIVE", ["Revoke card"]],
    ["DAMAGED", ["Mark printed", "Revoke card"]],
    ["REVOKED", []],
    ["LOST", []],
  ] as const)("offers the steps for a %s card", (status, expected) => {
    setData([card({ status })]);
    renderPanel();
    expect(stepButtons()).toEqual(expected);
  });

  it("offers each step only with its permission", () => {
    permissions = new Set(["id_cards.read", "id_cards.revoke"]);
    setData([card({ status: "DRAFT" })]);
    renderPanel();
    expect(stepButtons()).toEqual([]);
    cleanup();

    permissions = new Set(["id_cards.read", "id_cards.write"]);
    setData([card({ status: "PRINTED" })]);
    renderPanel();
    expect(stepButtons()).toEqual(["Given to sevadar"]);
  });

  it("hides the steps when the role allows them only at another centre", () => {
    byCentre = { "centre-1": new Set(["id_cards.read"]) };
    setData([card({ status: "DRAFT" })]);
    renderPanel();
    expect(stepButtons()).toEqual([]);
  });

  it("greys Mark printed with the server's reason and calls nothing", async () => {
    const user = userEvent.setup({ delay: null });
    setData(
      [card({ status: "DRAFT" })],
      history({ mark_printed_blocked_reason: NOT_ACTIVE }),
    );
    renderPanel();

    const mark = screen.getByRole("button", { name: "Mark printed" });
    expect(mark).toHaveAttribute("aria-disabled", "true");
    expect(screen.queryByText(NOT_ACTIVE)).not.toBeInTheDocument();
    await user.click(mark);
    expect(screen.getByText(NOT_ACTIVE)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(bulkMutate).not.toHaveBeenCalled();
    expect(
      screen.getByRole("button", { name: "Revoke card" }),
    ).not.toHaveAttribute("aria-disabled");
  });

  it("leaves Mark printed to the server when it sends no reason", () => {
    setData([card({ status: "DRAFT" })], history());
    renderPanel();
    expect(
      screen.getByRole("button", { name: "Mark printed" }),
    ).not.toHaveAttribute("aria-disabled");
  });

  it("asks the reprint reason when an old Damaged card is marked printed", async () => {
    const user = userEvent.setup({ delay: null });
    setData([
      card({ status: "DAMAGED", printed_before: true, download_format: "PDF" }),
    ]);
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Mark printed" }));
    expect(
      within(screen.getByRole("dialog")).getByText(
        "Why is 1 card printed again?",
      ),
    ).toBeInTheDocument();
  });

  it("marks the card printed through the dialog", async () => {
    const user = userEvent.setup({ delay: null });
    setData([card({ status: "DRAFT" })]);
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Mark printed" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByLabelText("PDF"));
    await user.click(
      within(dialog).getByRole("button", { name: "Mark printed" }),
    );
    expect(bulkMutate).toHaveBeenCalledWith({
      card_ids: ["row-1"],
      to_status: "PRINTED",
      print_format: "PDF",
    });
    expect(success).toHaveBeenCalledWith(
      "Jane Smith's card (card 336914) is marked as printed.",
    );
  });

  it("records who collected a printed card", async () => {
    const user = userEvent.setup({ delay: null });
    setData([card({ status: "PRINTED" })]);
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Given to sevadar" }));
    const dialog = screen.getByRole("dialog");
    await user.click(
      within(dialog).getByRole("button", { name: "Given to sevadar" }),
    );
    expect(bulkMutate).toHaveBeenCalledWith({
      card_ids: ["row-1"],
      to_status: "ACTIVE",
      handover: { handed_to: "SELF", handover_details: null },
    });
    expect(success).toHaveBeenCalledWith(
      "Jane Smith's card (card 336914) is marked as given to the sevadar.",
    );
  });

  it("revokes the card with a reason and explains revoking", async () => {
    const user = userEvent.setup({ delay: null });
    setData([card({ status: "ACTIVE" })]);
    renderPanel();

    expect(
      screen.getByText(
        "Revoking turns off this card's QR code at check-in. The sevadar keeps the same card ID. You can reinstate the card or issue a new card later.",
      ),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Revoke card" }));
    const dialog = screen.getByRole("dialog");
    await user.type(within(dialog).getByRole("textbox"), "Card was lost");
    await user.click(
      within(dialog).getByRole("button", { name: "Revoke card" }),
    );
    expect(bulkMutate).toHaveBeenCalledWith({
      card_ids: ["row-1"],
      to_status: "REVOKED",
      reason: "Card was lost",
    });
    expect(success).toHaveBeenCalledWith(
      "Jane Smith's card (card 336914) is revoked.",
    );
  });
});

function detailValue(term: string) {
  const dt = screen.getByText(term, { selector: "dt" });
  return dt.nextElementSibling?.textContent ?? "";
}

describe("IdCardPanel card details", () => {
  beforeEach(() => {
    permissions = new Set(ALL_PERMISSIONS);
    byCentre = {};
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("says the sevadar collected the card and when", () => {
    setData([
      card({
        status: "ACTIVE",
        handed_to: "SELF",
        handed_over_at: "2026-10-12T03:14:00Z",
      }),
    ]);
    renderPanel();
    expect(detailValue("Collected by")).toBe("The sevadar · 12 Oct 2026");
  });

  it("names someone else who collected the card", () => {
    setData([
      card({
        status: "ACTIVE",
        handed_to: "OTHER",
        handover_details: "Ravi Kumar, her brother",
        handed_over_at: "2026-10-12T15:30:00Z",
      }),
    ]);
    renderPanel();
    expect(detailValue("Collected by")).toBe(
      "Someone else (Ravi Kumar, her brother) · 13 Oct 2026",
    );
  });

  it("says nothing is recorded before the handover", () => {
    setData([card({ status: "PRINTED" })]);
    renderPanel();
    expect(detailValue("Collected by")).toBe("Not recorded");
  });

  it("shows the card's comments, or says there are none", () => {
    setData([card({ status: "ACTIVE", comments: "Photo taken again" })]);
    renderPanel();
    expect(detailValue("Comment")).toBe("Photo taken again");
    cleanup();

    setData([card({ status: "ACTIVE", comments: null })]);
    renderPanel();
    expect(detailValue("Comment")).toBe("No comment yet");
  });

  it("shows when the card was issued", () => {
    setData([card({ status: "ACTIVE" })]);
    renderPanel();
    expect(detailValue("Issued")).toBe("01 Oct 2026");
  });

  it("tags the current card under the card view", () => {
    setData([card({ status: "PRINTED" })]);
    renderPanel();
    expect(screen.getByText("Printed, not given yet")).toHaveClass(
      "id-card-tag--blue",
    );
  });

  it("greys the card view for a revoked card", () => {
    setData([card({ status: "REVOKED" })], history({ items: [REVOKED_ITEM] }));
    renderPanel();
    expect(
      screen.getByText("Revoked", { selector: ".id-card-tag" }),
    ).toHaveClass("id-card-tag--red");
    expect(
      screen.getByRole("figure", { name: "Front" }).closest(".id-card-view"),
    ).toHaveClass("id-card-view--out-of-use");
  });

  it("offers Show QR code only with read access at the card's centre", () => {
    setData([card({ status: "ACTIVE" })]);
    renderPanel();
    expect(
      screen.getByRole("button", { name: "Show QR code" }),
    ).toBeInTheDocument();
    cleanup();

    byCentre = { "centre-2": new Set() };
    setData([card({ status: "ACTIVE", centre_id: "centre-2" })]);
    renderPanel();
    expect(
      screen.queryByRole("button", { name: "Show QR code" }),
    ).not.toBeInTheDocument();
  });

  it("draws the card with the printed text the server sends", () => {
    setData([card({ status: "ACTIVE" })]);
    renderPanel();
    const front = within(screen.getByRole("figure", { name: "Front" }));
    expect(front.getByText("SOS")).toBeInTheDocument();
    expect(front.getByText("Melbourne")).toBeInTheDocument();
    const back = within(screen.getByRole("figure", { name: "Back" }));
    expect(back.getByText("336914")).toBeInTheDocument();
    expect(
      back.getByText("If lost/found, please return to:"),
    ).toBeInTheDocument();
    expect(back.getByText("1 Main Street")).toBeInTheDocument();
    expect(back.getByText("Carlton VIC 3053")).toBeInTheDocument();
  });

  it("says when the card was last used, or that it is not used yet", () => {
    setData(
      [card({ status: "ACTIVE" })],
      history({ last_used_at: "2026-11-08T07:42:00Z" }),
    );
    renderPanel();
    expect(
      screen.getByText("Last used: 08 Nov 2026, 06:42 pm"),
    ).toBeInTheDocument();
    cleanup();

    setData([card({ status: "ACTIVE" })], history({ last_used_at: null }));
    renderPanel();
    expect(screen.getByText("Last used: not yet")).toBeInTheDocument();
  });

  it("drops the card details link and keeps the way to ID Cards", () => {
    setData([card({ status: "ACTIVE" })]);
    renderPanel();
    expect(
      screen.queryByRole("link", { name: "View card details" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "ID Cards" })).toHaveAttribute(
      "href",
      "/id-cards",
    );
  });
});

describe("IdCardPanel card comment", () => {
  beforeEach(() => {
    permissions = new Set([...ALL_PERMISSIONS, "id_cards.write"]);
    byCentre = {};
    commentMutate.mockResolvedValue({});
  });
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("shows who added the latest comment and when", () => {
    setData(
      [card({ status: "ACTIVE", comments: "Photo is old" })],
      history({
        items: [
          {
            occurred_at: "2026-10-12T03:14:00Z",
            event_type: "COMMENT",
            actor_name: "Ravi Kumar",
            reason: "Photo is old",
            card_status: "ACTIVE",
          } as CardHistory["items"][number],
        ],
      }),
    );
    renderPanel();
    expect(detailValue("Comment")).toBe(
      "Photo is oldAdded by Ravi Kumar on 12 Oct 2026, 02:14 pm",
    );
  });

  it("shows the text alone when no comment event matches it", () => {
    setData([card({ status: "ACTIVE", comments: "From the old system" })]);
    renderPanel();
    expect(detailValue("Comment")).toBe("From the old system");
  });

  it("adds a comment from the profile", async () => {
    const user = userEvent.setup({ delay: null });
    setData([card({ status: "ACTIVE" })]);
    renderPanel();
    await user.click(screen.getByRole("button", { name: "Add comment" }));
    await user.type(
      screen.getByLabelText("Comment", { selector: "textarea" }),
      "Re-photo",
    );
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Add comment",
      }),
    );
    expect(commentMutate).toHaveBeenCalledWith({
      card_ids: ["row-1"],
      comment: "Re-photo",
    });
    expect(success).toHaveBeenCalledWith(
      "A comment was added to Jane Smith's card (card 336914).",
    );
  });

  it("hides Add comment without write access", () => {
    permissions = new Set(ALL_PERMISSIONS);
    setData([card({ status: "ACTIVE" })]);
    renderPanel();
    expect(
      screen.queryByRole("button", { name: "Add comment" }),
    ).not.toBeInTheDocument();
  });
});

describe("IdCardPanel flag tone", () => {
  beforeEach(() => {
    permissions = new Set(ALL_PERMISSIONS);
    byCentre = {};
  });
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("draws a revoked flag in red and a returned flag in amber", () => {
    setData([card({ status: "REVOKED" })], history({ items: [REVOKED_ITEM] }));
    renderPanel();
    const revoked = screen.getByRole("region", { name: "Card revoked" });
    expect(revoked).toHaveClass("id-card-flag", "id-card-flag--danger");
    expect(revoked).not.toHaveClass("id-card-flag--warning");
    cleanup();

    setData([card({ status: "RETURNED" })]);
    renderPanel();
    const returned = screen.getByRole("region", { name: "Card returned" });
    expect(returned).toHaveClass("id-card-flag", "id-card-flag--warning");
    expect(returned).not.toHaveClass("id-card-flag--danger");
  });
});

function controlNames(row: HTMLElement) {
  return Array.from(row.querySelectorAll("button, a")).map(
    (control) => control.textContent?.trim() ?? "",
  );
}

describe("IdCardPanel action layout", () => {
  beforeEach(() => {
    permissions = new Set([...WRITE_AND_REVOKE, "audit.read"]);
    byCentre = {};
  });
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("puts every card action in labelled rows on one grid", () => {
    setData([card({ status: "DRAFT" })]);
    renderPanel();
    const cardRow = screen.getByRole("group", { name: "Card" });
    const qrRow = screen.getByRole("group", { name: "QR code" });
    const goRow = screen.getByRole("group", { name: "Go to" });
    expect(controlNames(cardRow)).toEqual([
      "Mark printed",
      "Revoke card",
      "Add comment",
    ]);
    expect(controlNames(qrRow)).toEqual(["Reset QR code", "Undo QR reset"]);
    expect(controlNames(goRow)).toEqual(["ID Cards", "Card activity log"]);
    expect(
      within(goRow).getByRole("link", { name: "ID Cards" }),
    ).toHaveAttribute("href", "/id-cards");
    const grid = cardRow.parentElement;
    expect(grid).toHaveClass("id-card-actions");
    expect(qrRow.parentElement).toBe(grid);
    expect(goRow.parentElement).toBe(grid);
    expect(
      screen.queryByRole("group", { name: "Change status" }),
    ).not.toBeInTheDocument();
  });

  it("keeps the revoke explanation under the Card row", () => {
    setData([card({ status: "PRINTED" })]);
    renderPanel();
    const cardRow = screen.getByRole("group", { name: "Card" });
    expect(controlNames(cardRow)).toEqual([
      "Given to sevadar",
      "Revoke card",
      "Add comment",
    ]);
    expect(
      within(cardRow).getByText(/^Revoking turns off this card's QR code/),
    ).toBeInTheDocument();
  });

  it("shows a greyed action's reason inside its own row", async () => {
    const user = userEvent.setup({ delay: null });
    setData(
      [card({ status: "PRINTED" })],
      history({ undo_qr_reset_blocked_reason: UNDO_BLOCKED }),
    );
    renderPanel();
    const qrRow = screen.getByRole("group", { name: "QR code" });
    const undo = within(qrRow).getByRole("button", { name: "Undo QR reset" });
    expect(undo).toHaveAttribute("aria-disabled", "true");
    await user.click(undo);
    expect(within(qrRow).getByText(UNDO_BLOCKED)).toBeInTheDocument();
    expect(undoMutate).not.toHaveBeenCalled();
  });

  it("leaves out a row the role has nothing in", () => {
    permissions = new Set(["id_cards.read"]);
    setData([card({ status: "DRAFT" })]);
    renderPanel();
    expect(
      screen.queryByRole("group", { name: "Card" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("group", { name: "QR code" }),
    ).not.toBeInTheDocument();
    expect(controlNames(screen.getByRole("group", { name: "Go to" }))).toEqual([
      "ID Cards",
    ]);
  });
});

describe("IdCardPanel finish", () => {
  beforeEach(() => {
    permissions = new Set([...WRITE_AND_REVOKE, "audit.read"]);
    byCentre = {};
  });
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("names the card ID first in Card details, in the table's code style", () => {
    setData([card({ status: "ACTIVE" })]);
    renderPanel();
    const terms = screen
      .getAllByRole("term")
      .map((term) => term.textContent ?? "");
    expect(terms[0]).toBe("Card ID");
    const value = screen.getByText("336914", { selector: "code" });
    expect(value).toHaveClass("id-card-details__code");
  });

  it("puts the card and its details in one column and the history in the other", () => {
    setData([card({ status: "ACTIVE" })]);
    renderPanel();
    const columns = document.querySelectorAll(".id-card-panel__column");
    expect(columns).toHaveLength(2);
    const headings = (column: Element) =>
      Array.from(column.querySelectorAll("h2")).map((h) => h.textContent);
    expect(headings(columns[0])).toEqual(["ID Card", "Card details"]);
    expect(headings(columns[1])).toEqual(["Card history"]);
  });

  it("marks Revoke card with a quiet danger outline", () => {
    setData([card({ status: "DRAFT" })]);
    renderPanel();
    expect(screen.getByRole("button", { name: "Revoke card" })).toHaveClass(
      "btn-quiet-danger",
    );
    expect(screen.getByRole("button", { name: "Add comment" })).not.toHaveClass(
      "btn-quiet-danger",
    );
  });

  it("offers Show QR code for a card that is not printed", () => {
    setData([card({ status: "DRAFT", qr_credential_id: "code-1" })]);
    renderPanel();
    expect(
      screen.getByRole("button", { name: "Show QR code" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Not printed")).not.toBeInTheDocument();
  });

  it("says No QR code yet for a card with no QR code", () => {
    setData([card({ status: "DRAFT", qr_credential_id: null })]);
    renderPanel();
    expect(
      screen.queryByRole("button", { name: "Show QR code" }),
    ).not.toBeInTheDocument();
    expect(screen.getByText("No QR code yet")).toBeInTheDocument();
  });
});
