import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ActivityLogPage from "./page";

const useAuditLog = vi.fn();
const useAuditFilterOptions = vi.fn();

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("next/link", () => ({
  default: ({
    children,
    href,
  }: {
    children: React.ReactNode;
    href: string;
  }) => <a href={href}>{children}</a>,
}));
vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({ centreId: "centre-mel" }),
}));
vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({ can: () => true, isLoading: false }),
}));
vi.mock("@/lib/audit-log-api", () => ({
  useAuditLog: (params: unknown) => useAuditLog(params),
  useAuditFilterOptions: () => useAuditFilterOptions(),
  downloadAuditExport: vi.fn(),
}));

const item = {
  entity_type: "id_card",
  entity_reference: "card 36914 · Jane Smith",
  action: "id_card.transition",
  event_class: "DOMAIN_CHANGE",
  source: "API",
  schema_version: 1,
  field: "status",
  old_value: "DRAFT",
  new_value: "LOST",
  correlation_id: null,
  reason: "card_lost",
  redaction_policy: "default-v1",
  actor_name: "Sam Admin",
  created_at: "2026-10-12T04:14:00Z",
  action_label: "Card status changed",
  entity_label: "ID card",
  class_label: "Change to records",
  source_label: "SIMS app",
  field_label: "Status",
  old_display: "Not printed",
  new_display: "Lost",
  reason_display: "Card lost",
};

beforeEach(() => {
  useAuditLog.mockReturnValue({
    data: { total: 1, items: [item], snapshot_at: "2026-10-12T05:00:00Z" },
    isError: false,
    isLoading: false,
  });
  useAuditFilterOptions.mockReturnValue({
    data: {
      entity_types: [{ value: "id_card", label: "ID card" }],
      event_classes: [{ value: "DOMAIN_CHANGE", label: "Change to records" }],
      actions: [{ value: "id_card.revoke", label: "Card revoked" }],
      sources: [{ value: "API", label: "SIMS app" }],
    },
  });
});

afterEach(() => cleanup());

describe("ActivityLogPage", () => {
  it("has no kicker above the title", () => {
    render(<ActivityLogPage />);
    const title = screen.getByRole("heading", {
      level: 1,
      name: "Activity Log",
    });
    expect(title.previousElementSibling).toBeNull();
  });

  it("shows plain words and no raw codes in the table", () => {
    const { container } = render(<ActivityLogPage />);
    const row = screen.getAllByRole("row")[1];

    for (const text of [
      "ID card",
      "card 36914 · Jane Smith",
      "Card status changed",
      "Change to records",
      "SIMS app",
      "Status",
      "Not printed",
      "Lost",
      "Card lost",
    ]) {
      expect(within(row).getByText(text)).toBeVisible();
    }
    const tableText = container.querySelector("table")!.textContent!;
    for (const raw of [
      "DOMAIN_CHANGE",
      "id_card.",
      "DRAFT",
      "'",
      "Reference unavailable",
    ]) {
      expect(tableText).not.toContain(raw);
    }
  });

  it("keeps each When value on one line", () => {
    render(<ActivityLogPage />);
    const when = screen.getAllByRole("row")[1].querySelector("td")!;
    expect(when.style.whiteSpace).toBe("nowrap");
  });

  it("scrolls inside its card at a width where each column reads", () => {
    const { container } = render(<ActivityLogPage />);
    const table = container.querySelector("table")!;
    expect(table.closest(".scroll-cue__viewport")).not.toBeNull();
    expect(table.classList.contains("activity-log-tbl")).toBe(true);
  });

  it("labels the filters and keeps their values as codes", () => {
    render(<ActivityLogPage />);

    const kind = screen.getByLabelText("Filter by kind of activity");
    const option = within(kind).getByRole("option", {
      name: "Change to records",
    });
    expect(option).toHaveValue("DOMAIN_CHANGE");
    expect(
      within(screen.getByLabelText("Filter by source")).getByRole("option", {
        name: "SIMS app",
      }),
    ).toHaveValue("API");
    expect(
      within(screen.getByLabelText("Filter by action")).getByRole("option", {
        name: "Card revoked",
      }),
    ).toHaveValue("id_card.revoke");
    expect(
      within(screen.getByLabelText("Filter by record type")).getByRole(
        "option",
        {
          name: "ID card",
        },
      ),
    ).toHaveValue("id_card");
  });
});
