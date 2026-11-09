import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CardHistory, IdCardRead } from "@/lib/api-types";
import { IdCardPanel } from "./id-card-panel";

const useAllIdCards = vi.fn();
const useCardHistory = vi.fn();
const reinstateMutate = vi.fn();
const issueNewMutate = vi.fn();
const resetMutate = vi.fn();
const undoMutate = vi.fn();
let permissions = new Set<string>();
// Permissions held at one centre only; a centre not listed falls back to `permissions`.
let byCentre: Record<string, Set<string>> = {};

vi.mock("@/lib/id-cards-api", () => ({
  useAllIdCards: (...args: unknown[]) => useAllIdCards(...args),
  useCardHistory: (...args: unknown[]) => useCardHistory(...args),
  useReinstateCard: () => ({ mutateAsync: reinstateMutate, isPending: false }),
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

vi.mock("@/lib/feedback", () => ({ feedback: { success: vi.fn() } }));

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
    status: "DRAFT",
    issued_at: "2026-10-01T00:00:00Z",
    can_reinstate: false,
    can_issue_new: false,
    reinstate_blocked_reason: null,
    issue_new_blocked_reason: null,
    printed_before: false,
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
    ...overrides,
  };
}

function setData(cards: IdCardRead[], data: CardHistory = history()) {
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
        current_seva: null,
      }}
      name="Jane Smith"
      centreName="Melbourne"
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
    expect(screen.getByText("336914")).toBeInTheDocument();
    expect(screen.getByText("Not printed")).toBeInTheDocument();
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
      screen.getByRole("link", { name: "View card details" }),
    ).toHaveAttribute("href", "/id-cards/row-1");
    expect(
      screen.getByRole("link", { name: "Go to ID Cards" }),
    ).toHaveAttribute("href", "/id-cards");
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
