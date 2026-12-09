import * as React from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { IdentifierSearchResult } from "@/lib/api-types";
import { Topbar } from "./topbar";

const push = vi.fn();
const useIdentifierSearch = vi.fn();
const canInCentre = vi.fn();
let qrOnly = false;
let permissions: string[] = [];
const reviewCount = vi.fn((_enabled: boolean) => ({ data: 0 }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centres: [
      { id: "centre-1", name: "Melbourne", state: "VIC", code: "L8" },
      { id: "centre-2", name: "Adelaide", state: "SA", code: "L12" },
    ],
    centre: { id: "centre-1", name: "Melbourne", state: "VIC", code: "L8" },
    isAllCentres: false,
    setCentre: vi.fn(),
    setAllCentres: vi.fn(),
  }),
}));

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    canInCentre,
    can: (permission: string) => permissions.includes(permission),
    isQrOnly: qrOnly,
  }),
}));

vi.mock("@/lib/attendance-review-api", () => ({
  useReviewCount: (enabled: boolean) => reviewCount(enabled),
  useReviewQueueOn: () => ({ data: true }),
}));

vi.mock("@/lib/identifier-search-api", () => ({
  SEARCH_ENTITY_TYPES: ["sangat", "sevadar"],
  useIdentifierSearch: (...args: unknown[]) => useIdentifierSearch(...args),
}));

vi.mock("@/components/icon", () => ({
  Icon: ({ name }: { name: string }) => <span data-testid={`icon-${name}`} />,
}));

const result: IdentifierSearchResult = {
  centre_id: "centre-1",
  collision: false,
  display_name: "Alice Singh",
  entity_type: "sevadar",
  entity_uuid: "sevadar-1",
  human_ref: "SVD-MEL-000001",
  identifier_type: null,
  match_kind: "name",
  matched_identifier: null,
};

describe("Topbar search", () => {
  afterEach(cleanup);

  beforeEach(() => {
    push.mockReset();
    Object.defineProperty(window.navigator, "platform", {
      configurable: true,
      value: "Win32",
    });
    canInCentre.mockImplementation(
      (permission: string) => permission === "sevadar.read",
    );
    useIdentifierSearch.mockReturnValue({
      items: [result],
      truncated: false,
      isLoading: false,
      isError: false,
    });
  });

  it("limits search types to permissions in selected centre", () => {
    render(<Topbar />);

    expect(screen.getByText("Ctrl K")).toBeVisible();
    expect(useIdentifierSearch).toHaveBeenCalledWith("centre-1", "", [
      "sevadar",
    ]);
  });

  it("keeps centre switching focused on names, not internal metadata", async () => {
    const user = userEvent.setup({ delay: null });
    render(<Topbar />);

    await user.click(screen.getByRole("button", { name: "Melbourne" }));

    expect(
      screen.getByRole("menuitem", {
        name: /All.*every centre you can access/i,
      }),
    ).toBeVisible();
    expect(screen.getByRole("menuitem", { name: /Melbourne/ })).toBeVisible();
    expect(screen.getByRole("menuitem", { name: /Adelaide/ })).toBeVisible();
    expect(screen.queryByText("VIC")).not.toBeInTheDocument();
    expect(screen.queryByText("SA")).not.toBeInTheDocument();
    expect(screen.queryByText("L8")).not.toBeInTheDocument();
    expect(screen.queryByText("L12")).not.toBeInTheDocument();
    await user.keyboard("{End}");
    expect(screen.getByRole("menuitem", { name: "Adelaide" })).toHaveFocus();
    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByRole("menu")).not.toBeInTheDocument(),
    );
    expect(screen.getByRole("button", { name: "Melbourne" })).toHaveFocus();
  });

  it("opens with Cmd-K and navigates highlighted result", async () => {
    const user = userEvent.setup({ delay: null });
    Object.defineProperty(window.navigator, "platform", {
      configurable: true,
      value: "MacIntel",
    });
    render(<Topbar />);

    expect(screen.getByText("⌘K")).toBeVisible();
    fireEvent.keyDown(document, { key: "k", metaKey: true });
    const input = screen.getByRole("combobox");
    expect(input).toHaveFocus();

    await user.type(input, "Ali");
    expect(
      await screen.findByRole("option", { name: /Alice Singh/ }),
    ).toBeVisible();
    expect(
      screen.getByRole("option", { name: /SVD-MEL-000001/ }),
    ).toBeVisible();
    await user.keyboard("{Enter}");

    await waitFor(() =>
      expect(push).toHaveBeenCalledWith("/sevadars/sevadar-1"),
    );
  });
});

describe("Topbar QR-only", () => {
  afterEach(() => {
    qrOnly = false;
    cleanup();
  });

  it("hides centre switcher, search, bell and settings", () => {
    qrOnly = true;
    render(<Topbar />);
    expect(screen.queryByRole("button", { name: "Melbourne" })).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.queryByRole("button", { name: "Notifications" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
    expect(screen.getByRole("button", { name: "Open menu" })).toBeVisible();
  });
});

describe("Topbar bell", () => {
  afterEach(() => {
    permissions = [];
    cleanup();
  });

  beforeEach(() => {
    reviewCount.mockReturnValue({ data: 3 });
  });

  it("links approvers to the approvals page with the waiting count", () => {
    permissions = ["attendance.approve"];
    render(<Topbar />);
    const bell = screen.getByRole("link", {
      name: "Attendance approvals, 3 waiting",
    });
    expect(bell).toHaveAttribute("href", "/attendance/approvals");
    expect(bell).toHaveTextContent("3");
    expect(screen.queryByRole("button", { name: "Notifications" })).toBeNull();
  });

  it("keeps the plain bell for people who cannot approve", () => {
    permissions = ["attendance.manual"];
    render(<Topbar />);
    expect(screen.getByRole("button", { name: "Notifications" })).toBeVisible();
    expect(reviewCount).toHaveBeenCalledWith(false);
  });

  it("shows the approver link without a badge when nothing waits", () => {
    permissions = ["attendance.approve"];
    reviewCount.mockReturnValue({ data: 0 });
    render(<Topbar />);
    const bell = screen.getByRole("link", { name: "Attendance approvals" });
    expect(bell).not.toHaveTextContent("0");
  });

  it("gives a QR-only approver-shaped user no bell", () => {
    qrOnly = true;
    permissions = ["attendance.approve"];
    render(<Topbar />);
    expect(screen.queryByRole("link", { name: /approvals/ })).toBeNull();
    qrOnly = false;
  });
});
