import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(cleanup);
import { ReportsConfirmDialog } from "@/components/reports/reports-confirm-dialog";

describe("ReportsConfirmDialog", () => {
  it("renders title and body as an alertdialog and confirms", async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(
      <ReportsConfirmDialog
        open
        title="Delete “Old query”?"
        body="It isn’t on any dashboard. This can’t be undone."
        onConfirm={onConfirm}
        onCancel={onCancel}
      />,
    );
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    expect(screen.getByText("Delete “Old query”?")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Delete" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("cancels via Keep it and via Escape", async () => {
    const user = userEvent.setup();
    const onCancel = vi.fn();
    render(
      <ReportsConfirmDialog
        open
        title="Delete “Old query”?"
        body="Body"
        onConfirm={() => {}}
        onCancel={onCancel}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Keep it" }));
    expect(onCancel).toHaveBeenCalledTimes(1);
    await user.keyboard("{Escape}");
    expect(onCancel).toHaveBeenCalledTimes(2);
  });

  it("renders nothing when closed", () => {
    render(
      <ReportsConfirmDialog
        open={false}
        title="Delete?"
        body="Body"
        onConfirm={() => {}}
        onCancel={() => {}}
      />,
    );
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });
});
