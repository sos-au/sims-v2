import * as React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { IdCardRead } from "@/lib/api-types";
import IdCardsPage from "./page";

const useIdCards = vi.fn();
const downloadPdf = vi.fn();
const downloadBadgy = vi.fn();
const bulkMutate = vi.fn();
const commentMutate = vi.fn();
const failure = vi.fn();
const success = vi.fn();
let permissions = new Set<string>();
let centreId = "centre-1";
let allCentres = false;

vi.mock("@/lib/id-cards-api", () => ({
  useIdCards: (...args: unknown[]) => useIdCards(...args),
  useBulkTransitionIdCards: () => ({
    mutateAsync: bulkMutate,
    isPending: false,
  }),
  useAddCardComments: () => ({ mutateAsync: commentMutate, isPending: false }),
  downloadPaperPrintPdf: (...args: unknown[]) => downloadPdf(...args),
  downloadBadgyPackage: (...args: unknown[]) => downloadBadgy(...args),
  printDownloadErrorMessage: async (error: unknown, fallback: string) =>
    error instanceof Error ? error.message : fallback,
}));
vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centre: allCentres ? null : { id: centreId, name: "Centre" },
    centreId: allCentres ? null : centreId,
    isAllCentres: allCentres,
  }),
}));
vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    isLoading: false,
    canInCentre: (permission: string) => permissions.has(permission),
    can: (permission: string) => permissions.has(permission),
  }),
}));
vi.mock("@/lib/feedback", () => ({
  feedback: {
    success: (...a: unknown[]) => success(...a),
    error: (...a: unknown[]) => failure(...a),
  },
}));
vi.mock("@/lib/with-totp-step-up", () => ({
  withTotpStepUp: (action: () => Promise<unknown>) => action(),
}));
vi.mock("@/lib/api", () => ({
  default: {},
  fileUrl: (path: string | null | undefined) => path ?? undefined,
}));

function card(id: string, overrides: Partial<IdCardRead> = {}): IdCardRead {
  return {
    id,
    card_id: `card-${id}`,
    centre_id: "centre-1",
    sevadar_id: `sev-${id}`,
    sevadar_first_name: "Person",
    sevadar_last_name: id,
    status: "DRAFT",
    issued_at: "2026-10-01T00:00:00Z",
    can_reinstate: false,
    can_issue_new: false,
    printed_before: false,
    download_format: null,
    photo_url: "/p.jpg",
    ...overrides,
  };
}

function freshPages(): Record<number, IdCardRead[]> {
  return {
    0: [card("a"), card("b"), card("c", { status: "REVOKED" })],
    50: [card("d", { printed_before: true, download_format: "PDF" })],
  };
}

let PAGES = freshPages();

function renderPage() {
  const client = new QueryClient();
  return render(
    <QueryClientProvider client={client}>
      <IdCardsPage />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  PAGES = freshPages();
  permissions = new Set([
    "id_cards.read",
    "id_cards.write",
    "id_cards.print.pdf",
    "id_cards.print.badgy",
  ]);
  centreId = "centre-1";
  allCentres = false;
  useIdCards.mockImplementation((params: { offset: number }) => ({
    data: { items: PAGES[params.offset] ?? [], total: 60 },
    isLoading: false,
    isError: false,
    refetch: vi.fn(),
  }));
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function bar() {
  return within(screen.getByRole("region", { name: "Selected cards" }));
}

function rowCheckbox(name: string) {
  const row = screen.getByText(name).closest("tr");
  if (!row) throw new Error(`no row for ${name}`);
  return within(row).getByLabelText(new RegExp(`^Select ${name} \\(card `));
}

describe("ID Cards screen", () => {
  it("starts with no status filter", () => {
    renderPage();
    expect(useIdCards.mock.calls[0][0]).toMatchObject({ statuses: [] });
    expect(screen.getByRole("button", { name: "Not printed" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  it("sends several chosen statuses", async () => {
    const user = userEvent.setup({ delay: null });
    renderPage();
    await user.click(screen.getByRole("button", { name: "Not printed" }));
    await user.click(screen.getByRole("button", { name: "Printed" }));
    const last = useIdCards.mock.calls.at(-1)?.[0];
    expect(last.statuses).toEqual(["DRAFT", "PRINTED"]);
  });

  it("shows the print buttons only with their permissions", () => {
    permissions.delete("id_cards.print.badgy");
    renderPage();
    expect(
      screen.getByRole("button", { name: "Print as PDF" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Print for Badgy" }),
    ).not.toBeInTheDocument();
  });

  it("groups the bar into Print and Change status", () => {
    permissions.add("id_cards.revoke");
    renderPage();
    const print = bar().getByRole("group", { name: "Print" });
    expect(
      within(print)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Print as PDF", "Print for Badgy"]);
    const change = bar().getByRole("group", { name: "Change status" });
    expect(
      within(change)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Mark printed", "Given to sevadar", "Revoke card"]);
    expect(
      within(change).getByRole("button", { name: "Revoke card" }),
    ).toHaveClass("btn-quiet-danger");
    const selectionGroup = bar().getByRole("group", { name: "Selection" });
    expect(
      within(selectionGroup)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Clear selection"]);
  });

  it("explains a print click with nothing selected and calls nothing", async () => {
    const user = userEvent.setup({ delay: null });
    renderPage();
    const pdf = screen.getByRole("button", { name: "Print as PDF" });
    expect(pdf).toHaveAttribute("aria-disabled", "true");
    await user.click(pdf);
    expect(
      screen.getByText(
        "Print as PDF cannot be started because no cards are selected. Select one or more cards, then try again.",
      ),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Print for Badgy" }));
    expect(
      screen.getByText(
        "Print for Badgy cannot be started because no cards are selected. Select one or more cards, then try again.",
      ),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(
      screen.getByText("There is no selection to clear."),
    ).toBeInTheDocument();
    expect(downloadPdf).not.toHaveBeenCalled();
    expect(downloadBadgy).not.toHaveBeenCalled();
  });

  it("leaves closed rows unselectable", () => {
    renderPage();
    expect(rowCheckbox("Person c")).toBeDisabled();
    expect(rowCheckbox("Person a")).toBeEnabled();
  });

  it("keeps the selection across pages and Clear selection empties it", async () => {
    const user = userEvent.setup({ delay: null });
    renderPage();
    await user.click(rowCheckbox("Person a"));
    await user.click(screen.getByRole("button", { name: /Next/ }));
    await user.click(rowCheckbox("Person d"));
    expect(screen.getByText("2 cards selected")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Previous/ }));
    expect(rowCheckbox("Person a")).toBeChecked();
    await user.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(rowCheckbox("Person a")).not.toBeChecked();
    expect(screen.queryByText(/cards? selected/)).not.toBeInTheDocument();
  });

  it("clears the selection when the centre changes", async () => {
    const user = userEvent.setup({ delay: null });
    const view = renderPage();
    await user.click(rowCheckbox("Person a"));
    centreId = "centre-2";
    view.rerender(
      <QueryClientProvider client={new QueryClient()}>
        <IdCardsPage />
      </QueryClientProvider>,
    );
    expect(rowCheckbox("Person a")).not.toBeChecked();
  });

  it("prints the selection as PDF, clears it and says so", async () => {
    const user = userEvent.setup({ delay: null });
    downloadPdf.mockResolvedValue({
      itemCount: 2,
      filename: "cards.pdf",
      placeholderCount: 0,
      skippedMissingPhoto: 0,
    });
    renderPage();
    await user.click(rowCheckbox("Person a"));
    await user.click(rowCheckbox("Person b"));
    await user.click(screen.getByRole("button", { name: "Print as PDF" }));
    await waitFor(() =>
      expect(downloadPdf).toHaveBeenCalledWith({
        centre_id: "centre-1",
        sevadar_ids: ["sev-a", "sev-b"],
        require_photo: true,
      }),
    );
    expect(success).toHaveBeenCalledWith("2 cards are downloaded as a PDF.");
    await waitFor(() => expect(rowCheckbox("Person a")).not.toBeChecked());
  });

  it("shows a print refusal word for word and keeps the selection", async () => {
    const user = userEvent.setup({ delay: null });
    const text =
      "Print as PDF cannot be completed because Person a (card card-a) is not Active. No cards were printed. Change the sevadar status to Active, then try again.";
    downloadPdf.mockRejectedValue(new Error(text));
    renderPage();
    await user.click(rowCheckbox("Person a"));
    await user.click(screen.getByRole("button", { name: "Print as PDF" }));
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(rowCheckbox("Person a")).toBeChecked();
  });

  it("offers a placeholder photo with a required reason", async () => {
    const user = userEvent.setup({ delay: null });
    permissions.add("id_cards.placeholder_photo.approve");
    PAGES[0] = [card("a", { photo_url: null }), card("b")];
    downloadPdf.mockResolvedValue({ itemCount: 1, filename: "x.pdf" });
    renderPage();
    expect(
      screen.getAllByLabelText(/Use gender-based placeholder/),
    ).toHaveLength(1);
    await user.click(
      screen.getByLabelText("Use gender-based placeholder for Person a"),
    );
    expect(rowCheckbox("Person a")).toBeChecked();
    await user.click(screen.getByRole("button", { name: "Print as PDF" }));
    expect(
      screen.getByText(
        "Print as PDF cannot be started because placeholder photos need a reason. Type the reason, then try again.",
      ),
    ).toBeInTheDocument();
    expect(downloadPdf).not.toHaveBeenCalled();
    await user.type(
      screen.getByLabelText(/Reason for using placeholder photos/),
      "Photo not taken yet",
    );
    await user.click(screen.getByRole("button", { name: "Print as PDF" }));
    await waitFor(() =>
      expect(downloadPdf).toHaveBeenCalledWith({
        centre_id: "centre-1",
        sevadar_ids: ["sev-a"],
        require_photo: true,
        placeholder_sevadar_ids: ["sev-a"],
        placeholder_reason: "Photo not taken yet",
      }),
    );
  });

  it("offers no placeholder without the permission", () => {
    PAGES[0] = [card("a", { photo_url: null })];
    renderPage();
    expect(
      screen.queryByLabelText(/Use gender-based placeholder/),
    ).not.toBeInTheDocument();
  });

  it("opens Mark printed for cards chosen on several pages", async () => {
    const user = userEvent.setup({ delay: null });
    renderPage();
    await user.click(rowCheckbox("Person a"));
    await user.click(screen.getByRole("button", { name: /Next/ }));
    await user.click(rowCheckbox("Person d"));
    await user.click(screen.getByRole("button", { name: "Mark printed" }));
    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText(
        "1 of the 2 selected cards have no recorded download. Choose how they were printed.",
      ),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText("The reason applies to the reprints only."),
    ).toBeInTheDocument();
  });

  it("does not repeat the card ID as a SIMS v1 line", () => {
    renderPage();
    expect(screen.queryByText(/SIMS v1 card ID/)).not.toBeInTheDocument();
  });

  it("opens the sevadar's profile on the ID Card tab from a row", () => {
    renderPage();
    const row = screen.getByText("Person a").closest("tr");
    if (!row) throw new Error("no row for Person a");
    expect(within(row).getByRole("link")).toHaveAttribute(
      "href",
      "/sevadars/sev-a?tab=ID%20Card",
    );
  });

  it("offers Given to sevadar and Revoke card and greys them with a reason", async () => {
    const user = userEvent.setup({ delay: null });
    permissions.add("id_cards.revoke");
    renderPage();
    await user.click(bar().getByRole("button", { name: "Given to sevadar" }));
    expect(
      screen.getByText(
        "Given to sevadar cannot be started because no cards are selected. Select one or more cards, then try again.",
      ),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Revoke card" }));
    expect(
      screen.getByText(
        "Revoke card cannot be started because no cards are selected. Select one or more cards, then try again.",
      ),
    ).toBeInTheDocument();
  });

  it("offers Revoke card only with both revoke and write access", () => {
    permissions.add("id_cards.revoke");
    permissions.delete("id_cards.write");
    renderPage();
    expect(
      bar().queryByRole("button", { name: "Revoke card" }),
    ).not.toBeInTheDocument();
    cleanup();

    permissions.add("id_cards.write");
    renderPage();
    expect(
      bar().getByRole("button", { name: "Revoke card" }),
    ).toBeInTheDocument();
  });

  it("greys Add comment with the reason until cards are selected", async () => {
    const user = userEvent.setup({ delay: null });
    renderPage();
    const button = bar().getByRole("button", { name: "Add comment" });
    expect(button).toHaveAttribute("aria-disabled", "true");
    await user.click(button);
    expect(
      screen.getByText(
        "Add comment cannot be started because no cards are selected. Select one or more cards, then try again.",
      ),
    ).toBeInTheDocument();
  });

  it("adds one comment to every selected card", async () => {
    const user = userEvent.setup({ delay: null });
    commentMutate.mockResolvedValue({ items: [] });
    renderPage();
    await user.click(rowCheckbox("Person a"));
    await user.click(rowCheckbox("Person b"));
    await user.click(bar().getByRole("button", { name: "Add comment" }));
    const dialog = within(screen.getByRole("dialog"));
    await user.type(dialog.getByLabelText("Comment"), "Reprint soon");
    await user.click(dialog.getByRole("button", { name: "Add comment" }));
    await waitFor(() =>
      expect(commentMutate).toHaveBeenCalledWith({
        card_ids: ["a", "b"],
        comment: "Reprint soon",
      }),
    );
    expect(success).toHaveBeenCalledWith("A comment was added to 2 cards.");
  });

  it("hides Add comment without write access", () => {
    permissions.delete("id_cards.write");
    renderPage();
    expect(
      bar().queryByRole("button", { name: "Add comment" }),
    ).not.toBeInTheDocument();
  });

  it("hides the bulk actions without their permissions", () => {
    permissions.delete("id_cards.write");
    renderPage();
    expect(
      screen.queryByRole("button", { name: "Revoke card" }),
    ).not.toBeInTheDocument();
    expect(
      bar().queryByRole("button", { name: "Given to sevadar" }),
    ).not.toBeInTheDocument();
  });

  it("ignores a second PDF click while the download runs", async () => {
    const user = userEvent.setup({ delay: null });
    let finish: (value: unknown) => void = () => {};
    downloadPdf.mockReturnValue(
      new Promise((resolve) => {
        finish = resolve;
      }),
    );
    renderPage();
    await user.click(rowCheckbox("Person a"));
    const pdf = screen.getByRole("button", { name: "Print as PDF" });
    await user.click(pdf);
    await user.click(pdf);
    expect(downloadPdf).toHaveBeenCalledTimes(1);
    expect(pdf).toHaveAttribute("aria-busy", "true");
    expect(pdf).toHaveAttribute("aria-disabled", "true");
    expect(
      screen.getByText(
        "Downloading the cards. Wait for the download to finish.",
      ),
    ).toBeInTheDocument();
    finish({ itemCount: 1 });
    await waitFor(() => expect(pdf).not.toHaveAttribute("aria-busy"));
    await waitFor(() => expect(rowCheckbox("Person a")).not.toBeChecked());
    expect(success).toHaveBeenCalledWith("1 card is downloaded as a PDF.");
  });

  it("removes a card that is no longer live and says so", async () => {
    const user = userEvent.setup({ delay: null });
    const view = renderPage();
    await user.click(rowCheckbox("Person a"));
    PAGES[0] = [card("a", { status: "REVOKED" }), card("b")];
    view.rerender(
      <QueryClientProvider client={new QueryClient()}>
        <IdCardsPage />
      </QueryClientProvider>,
    );
    expect(
      await screen.findByText(
        "1 selected card is no longer current and was removed from the selection.",
      ),
    ).toBeInTheDocument();
  });

  it("explains that printing needs one centre when All centres is chosen", async () => {
    const user = userEvent.setup({ delay: null });
    allCentres = true;
    renderPage();
    expect(
      screen.getByText(
        "Cards of Active sevadars at all centres. Print them, then mark them as printed. Each sevadar shows once. Choose a status to see every card with that status.",
      ),
    ).toBeInTheDocument();
    await user.click(rowCheckbox("Person a"));
    const pdf = bar().getByRole("button", { name: "Print as PDF" });
    expect(pdf).toHaveAttribute("aria-disabled", "true");
    await user.click(pdf);
    expect(
      screen.getByText(
        "Print as PDF cannot be started because no single centre is chosen. Choose a centre at the top of the page, then try again.",
      ),
    ).toBeInTheDocument();
    expect(downloadPdf).not.toHaveBeenCalled();
  });

  it("says how to find a card when the filters match nothing", () => {
    useIdCards.mockReturnValue({
      data: { items: [], total: 0 },
      isLoading: false,
      isError: false,
      refetch: vi.fn(),
    });
    renderPage();
    expect(screen.queryByText(/Issue a card/)).not.toBeInTheDocument();
    expect(
      screen.queryByText(/to issue the first card/),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("textbox", { name: "Search by name or card ID" }),
    ).toHaveAttribute("placeholder", "Name or card ID…");
  });

  it("names the filters in the empty state once a filter is set", async () => {
    const user = userEvent.setup({ delay: null });
    useIdCards.mockReturnValue({
      data: { items: [], total: 0 },
      isLoading: false,
      isError: false,
      refetch: vi.fn(),
    });
    renderPage();
    await user.click(screen.getByRole("button", { name: "Not printed" }));
    expect(
      screen.getByText(
        "No cards match these filters. Clear a filter or search for another name or card ID.",
      ),
    ).toBeInTheDocument();
  });

  it("says plainly that the role cannot see ID cards", () => {
    permissions = new Set();
    renderPage();
    expect(
      screen.getByText(
        "The ID card register cannot be shown because your role does not allow you to see ID cards. Ask your administrator for access.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText("id_cards.read")).not.toBeInTheDocument();
  });

  it("shows the server's reason when the card list cannot load", () => {
    const text =
      "ID cards cannot be shown because your role does not allow you to see ID cards at Centre. Ask your administrator for access, then try again.";
    useIdCards.mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
      error: new Error(text),
      refetch: vi.fn(),
    });
    renderPage();
    expect(screen.getByText(text)).toBeInTheDocument();
    expect(
      screen.queryByText("Could not load ID cards."),
    ).not.toBeInTheDocument();
  });
});
