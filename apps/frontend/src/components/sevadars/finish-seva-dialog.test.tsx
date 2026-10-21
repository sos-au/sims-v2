import * as React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SevaRecord } from "@/lib/api-types";
import type * as Utils from "@/lib/utils";
import { FinishSevaDialog } from "./finish-seva-dialog";

const updateMutate = vi.fn();

vi.mock("@/lib/seva-api", () => ({
  useUpdateSeva: () => ({ mutate: updateMutate, isPending: false }),
}));

vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({ centre: { timezone: "Australia/Melbourne" } }),
}));

vi.mock("@/lib/utils", async (importOriginal) => {
  const actual = await importOriginal<typeof Utils>();
  return { ...actual, getTodayIsoDate: () => "2026-09-01" };
});

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

const seva: SevaRecord = {
  id: "seva-1",
  seva_area_id: "leaf-1",
  category: "Administration",
  area: "Kitchen",
  sub_area: "Kitchen",
  role: "SEVADAR",
  status: "ACTIVE",
  start_date: "2026-01-01",
  end_date: null,
  event_id: "event-1",
  event_name: "Weekly satsang",
  comments: "Existing note",
};

beforeEach(() => updateMutate.mockReset());

afterEach(() => cleanup());

describe("FinishSevaDialog comments", () => {
  it("seeds the existing note and sends a trimmed replacement", async () => {
    const user = userEvent.setup({ delay: null });
    render(
      <FinishSevaDialog
        open
        onOpenChange={vi.fn()}
        sevadarId="sevadar-1"
        seva={seva}
      />,
    );

    const comments = screen.getByLabelText("Comments");
    expect(comments).toHaveValue("Existing note");
    await user.clear(comments);
    await user.type(comments, "  Closing note  ");
    await user.click(screen.getByRole("button", { name: "Finish seva" }));

    expect(updateMutate).toHaveBeenCalledOnce();
    expect(updateMutate.mock.calls[0][0]).toMatchObject({
      sevaId: "seva-1",
      body: {
        status: "CLOSED",
        end_date: "2026-09-01",
        comments: "Closing note",
      },
    });
  });
});
