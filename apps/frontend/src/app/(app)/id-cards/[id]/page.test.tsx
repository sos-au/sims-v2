import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CardHistory, IdCardDetail } from "@/lib/api-types";
import IdCardDetailPage from "./page";

const useIdCard = vi.fn();
const useCardHistory = vi.fn();
const bulkMutate = vi.fn();
const reinstateMutate = vi.fn();
const issueNewMutate = vi.fn();
const success = vi.fn();
let permissions = new Set<string>();
// Permissions held at one centre only; a centre not listed falls back to `permissions`.
let byCentre: Record<string, Set<string>> = {};
let qrImage: Record<string, unknown> = { data: undefined, isLoading: false };

vi.mock("next/navigation", () => ({
  useParams: () => ({ id: "row-1" }),
}));
vi.mock("@/lib/id-cards-api", () => ({
  useIdCard: (...args: unknown[]) => useIdCard(...args),
  useIdCardQrImage: () => qrImage,
  useCardHistory: (...args: unknown[]) => useCardHistory(...args),
  useBulkTransitionIdCards: () => ({
    mutateAsync: bulkMutate,
    isPending: false,
  }),
  useReinstateCard: () => ({ mutateAsync: reinstateMutate, isPending: false }),
  useIssueNewCard: () => ({ mutateAsync: issueNewMutate, isPending: false }),
}));
vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    isLoading: false,
    can: (permission: string) => permissions.has(permission),
    canInCentre: (permission: string, centreId: string | null | undefined) =>
      ((centreId && byCentre[centreId]) || permissions).has(permission),
  }),
}));
vi.mock("@/lib/feedback", () => ({
  feedback: { success: (...a: unknown[]) => success(...a) },
}));
vi.mock("@/lib/api", () => ({
  default: {},
  fileUrl: (path: string | null | undefined) => path ?? undefined,
}));

const WRITE = ["id_cards.read", "id_cards.write"];
const ALL = [...WRITE, "id_cards.revoke"];
const REINSTATE_BLOCKED =
  "Reinstate card cannot be completed because Jane Smith's card (card 36914) was revoked before SIMS recorded its earlier status. Choose Issue new card instead.";

function detail(overrides: Partial<IdCardDetail> = {}): IdCardDetail {
  return {
    id: "row-1",
    card_id: "36914",
    centre_id: "centre-1",
    sevadar_id: "sev-1",
    sevadar_first_name: "Jane",
    sevadar_last_name: "Smith",
    status: "DRAFT",
    issued_at: "2026-09-01T00:00:00Z",
    events: [],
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

function history(): CardHistory {
  return {
    time_zone: "Australia/Melbourne",
    counts: {
      printed: 1,
      reprinted: 0,
      qr_reset: 0,
      revoked: 1,
      reinstated: 0,
      new_card_issued: 0,
    },
    items: [
      {
        event_type: "REVOKED",
        card_status: "REVOKED",
        occurred_at: "2026-09-01T02:14:00Z",
        actor_name: "Sam Lee",
        reason: "Card was lost",
      },
    ],
    reset_qr_blocked_reason: null,
    undo_qr_reset_blocked_reason: null,
  } as CardHistory;
}

function show(card: IdCardDetail, perms: string[] = ALL) {
  permissions = new Set(perms);
  useIdCard.mockReturnValue({ data: card, isLoading: false, isError: false });
  render(<IdCardDetailPage />);
}

beforeEach(() => {
  byCentre = {};
  qrImage = { data: undefined, isLoading: false };
  useCardHistory.mockReturnValue({ data: history() });
  bulkMutate.mockResolvedValue({});
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function buttonNames() {
  return screen.getAllByRole("button").map((b) => b.textContent?.trim() ?? "");
}

describe("card entry page", () => {
  it("has no replace section", () => {
    show(detail({ status: "PRINTED" }));
    expect(screen.queryByText(/replace/i)).toBeNull();
    expect(screen.queryByText(/successor/i)).toBeNull();
  });

  it("shows plain status labels, not codes", () => {
    show(detail({ status: "ACTIVE" }));
    expect(screen.getAllByText("Given to sevadar").length).toBeGreaterThan(0);
    expect(screen.queryByText("ACTIVE")).toBeNull();
  });

  it.each([
    ["DRAFT", ["Mark printed", "Revoke card"]],
    ["PRINTED", ["Given to sevadar", "Revoke card"]],
    ["ACTIVE", ["Revoke card"]],
  ] as const)("offers only the allowed actions for %s", (status, expected) => {
    show(detail({ status }));
    const names = buttonNames().filter((n) =>
      ["Mark printed", "Given to sevadar", "Revoke card"].includes(n),
    );
    expect(names).toEqual(expected);
  });

  it("hides actions the user has no permission for", () => {
    show(detail({ status: "DRAFT" }), ["id_cards.read", "id_cards.revoke"]);
    expect(buttonNames()).not.toContain("Mark printed");
    expect(buttonNames()).toContain("Revoke card");
    cleanup();
    show(detail({ status: "DRAFT" }), WRITE);
    expect(buttonNames()).toContain("Mark printed");
    expect(buttonNames()).not.toContain("Revoke card");
  });

  it("explains revoking in plain words", () => {
    show(detail({ status: "PRINTED" }));
    expect(
      screen.getByText(
        "Revoking turns off this card's QR code at check-in. The sevadar keeps the same card ID. You can reinstate the card or issue a new card later.",
      ),
    ).toBeTruthy();
  });

  it("marks printed through the dialog and asks the format when none is recorded", async () => {
    const user = userEvent.setup();
    show(detail({ status: "DRAFT", download_format: null }));
    await user.click(screen.getByRole("button", { name: "Mark printed" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/no recorded download/)).toBeTruthy();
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
      "Jane Smith's card (card 36914) is marked as printed.",
    );
  });

  it("does not ask the format when a download is recorded", async () => {
    const user = userEvent.setup();
    show(detail({ status: "DRAFT", download_format: "PDF" }));
    await user.click(screen.getByRole("button", { name: "Mark printed" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).queryByText(/no recorded download/)).toBeNull();
  });

  it("gives a printed card to the sevadar with a handover and a reason", async () => {
    const user = userEvent.setup();
    show(detail({ status: "PRINTED" }));
    await user.click(screen.getByRole("button", { name: "Given to sevadar" }));
    const dialog = screen.getByRole("dialog");
    await user.type(within(dialog).getByRole("textbox"), "Collected at desk");
    await user.click(
      within(dialog).getByRole("button", { name: "Given to sevadar" }),
    );
    expect(bulkMutate).toHaveBeenCalledWith({
      card_ids: ["row-1"],
      to_status: "ACTIVE",
      reason: "Collected at desk",
      handover: { handed_to: "SELF", handover_details: null },
    });
    expect(success).toHaveBeenCalledWith(
      "Jane Smith's card (card 36914) is marked as given to the sevadar.",
    );
  });

  it("revokes with a required reason", async () => {
    const user = userEvent.setup();
    show(detail({ status: "ACTIVE" }));
    await user.click(screen.getByRole("button", { name: "Revoke card" }));
    const dialog = screen.getByRole("dialog");
    await user.click(
      within(dialog).getByRole("button", { name: "Revoke card" }),
    );
    expect(bulkMutate).not.toHaveBeenCalled();
    await user.type(within(dialog).getByRole("textbox"), "Card was lost");
    await user.click(
      within(dialog).getByRole("button", { name: "Revoke card" }),
    );
    expect(bulkMutate).toHaveBeenCalledWith({
      card_ids: ["row-1"],
      to_status: "REVOKED",
      reason: "Card was lost",
    });
  });
});

describe("access and history requests", () => {
  it("makes no history request for a Printed card", () => {
    show(detail({ status: "PRINTED" }));
    expect(useCardHistory).toHaveBeenCalledWith("sev-1", false);
  });

  it("requests history for a revoked card with no newer card", () => {
    show(detail({ status: "REVOKED" }));
    expect(useCardHistory).toHaveBeenCalledWith("sev-1", true);
  });

  it("shows a plain message without read permission", () => {
    show(detail(), []);
    expect(
      screen.getByText(
        "This ID card cannot be shown because your role does not allow you to see ID cards. Ask your administrator for access.",
      ),
    ).toBeTruthy();
  });
});

describe("revoked card entry", () => {
  it("shows the flag with reason, who and when, and both actions", () => {
    show(detail({ status: "REVOKED" }));
    expect(screen.getByRole("heading", { name: "Card revoked" })).toBeTruthy();
    expect(screen.getByText(/Revoked by Sam Lee on/)).toBeTruthy();
    expect(screen.getByText("Reason: Card was lost")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Reinstate card" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Issue new card" })).toBeTruthy();
    expect(buttonNames()).not.toContain("Revoke card");
  });

  it("shows the Returned flag for a returned card", () => {
    show(detail({ status: "RETURNED" }));
    expect(screen.getByRole("heading", { name: "Card returned" })).toBeTruthy();
  });

  it("greys a blocked action, shows the server reason and calls nothing", async () => {
    const user = userEvent.setup();
    show(
      detail({
        status: "REVOKED",
        reinstate_blocked_reason: REINSTATE_BLOCKED,
      }),
    );
    const button = screen.getByRole("button", { name: /Reinstate card/ });
    expect(button.getAttribute("aria-disabled")).toBe("true");
    await user.click(button);
    expect(screen.getByText(REINSTATE_BLOCKED)).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(reinstateMutate).not.toHaveBeenCalled();
  });

  it("opens the lifecycle dialog for an allowed action", async () => {
    const user = userEvent.setup();
    show(detail({ status: "REVOKED" }));
    await user.click(screen.getByRole("button", { name: "Issue new card" }));
    expect(
      screen.getByRole("dialog", { name: "Issue a new card for Jane Smith?" }),
    ).toBeTruthy();
  });

  it("hides the actions without the revoke permission", () => {
    show(detail({ status: "REVOKED" }), WRITE);
    expect(screen.getByRole("heading", { name: "Card revoked" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Reinstate card" })).toBeNull();
  });

  it("links to the newer card and offers no actions", () => {
    show(detail({ status: "REVOKED", replaced_by_id: "row-2" }));
    const link = screen.getByRole("link", { name: "Open the newer card" });
    expect(link.getAttribute("href")).toBe("/id-cards/row-2");
    expect(screen.queryByRole("button", { name: "Reinstate card" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Issue new card" })).toBeNull();
  });
});

describe("entry page hardening", () => {
  it("hides actions when the role allows them only at another centre", () => {
    byCentre = { "centre-1": new Set(["id_cards.read"]) };
    show(detail({ status: "DRAFT" }));
    expect(screen.queryByRole("button", { name: "Mark printed" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Revoke card" })).toBeNull();
  });

  it("shows the server's reason when the card cannot be shown", () => {
    const text =
      "The ID card cannot be shown because it no longer exists. Refresh the page.";
    permissions = new Set(ALL);
    useIdCard.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
      error: new Error(text),
    });
    render(<IdCardDetailPage />);
    expect(screen.getByText(text)).toBeTruthy();
    expect(screen.queryByText("ID card not found.")).toBeNull();
  });

  it("shows the server's reason when the printed QR cannot be shown", () => {
    const text =
      "Show QR code cannot be completed because no QR code has been printed for Jane Smith's card (card 36914). Print the card first, then try again.";
    qrImage = {
      data: undefined,
      isLoading: false,
      isError: true,
      error: new Error(text),
    };
    show(detail());
    expect(screen.getByText(text)).toBeTruthy();
    expect(screen.queryByText(/snapshot/i)).toBeNull();
  });

  it("shows the date and time of each event", () => {
    show(
      detail({
        events: [
          {
            id: "ev-1",
            id_card_id: "row-1",
            event_type: "MARKED_PRINTED",
            source: "UI",
            occurred_at: "2026-09-01T02:14:00Z",
          },
        ],
      }),
    );
    expect(screen.getByText(/01 Sep 2026, 12:14 pm/)).toBeTruthy();
  });
});
