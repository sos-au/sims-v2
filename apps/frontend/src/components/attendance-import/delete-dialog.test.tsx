import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DeleteDialog } from "./delete-dialog";

const deleteMutate = vi.fn();
let perms = new Set(["attendance_import.delete"]);

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    isLoading: false,
    canInCentre: (p: string | string[]) => [p].flat().some((x) => perms.has(x)),
  }),
}));

vi.mock("@/lib/attendance-intake-api", () => ({
  useDeleteRecords: () => ({ mutate: deleteMutate, isPending: false }),
  useBulkDelete: () => ({ mutate: vi.fn(), isPending: false }),
}));

afterEach(() => {
  cleanup();
  deleteMutate.mockReset();
  perms = new Set(["attendance_import.delete"]);
});

const rows = [
  { record_id: "r1", row_version: 2 },
  { record_id: "r2", row_version: 1 },
];

function renderDialog() {
  render(
    <DeleteDialog
      centreId="c-1"
      rows={rows}
      personName="Rajes Kumar"
      onDone={vi.fn()}
    />,
  );
}

async function open() {
  await userEvent.click(
    screen.getByRole("button", { name: "Not a sevadar: delete" }),
  );
}

describe("DeleteDialog", () => {
  it("offers the five reasons in plain words", async () => {
    renderDialog();
    await open();
    const names = screen
      .getAllByRole("radio")
      .map((radio) => radio.closest("label")?.textContent);
    expect(names).toEqual([
      "Contractor",
      "Delivery",
      "Visitor (not a sevadar)",
      "Test or junk entry",
      "Other",
    ]);
  });

  it("deletes with the chosen reason", async () => {
    renderDialog();
    await open();
    await userEvent.click(screen.getByRole("radio", { name: "Contractor" }));
    await userEvent.click(
      screen.getByRole("button", { name: "Delete 2 check-ins" }),
    );
    expect(deleteMutate).toHaveBeenCalledTimes(1);
    expect(deleteMutate.mock.calls[0][0]).toEqual({
      centre_id: "c-1",
      rows,
      reason_code: "CONTRACTOR",
      reason_text: null,
    });
  });

  it("needs typed text for Other", async () => {
    renderDialog();
    await open();
    await userEvent.click(screen.getByRole("radio", { name: "Other" }));
    await userEvent.click(
      screen.getByRole("button", { name: "Delete 2 check-ins" }),
    );
    expect(deleteMutate).not.toHaveBeenCalled();
    expect(
      screen.getByText(
        "The check-ins were not deleted: a reason is needed for Other. Type the reason and try again.",
      ),
    ).toBeInTheDocument();
    await userEvent.type(
      screen.getByLabelText("Type the reason"),
      "Builder's labourer",
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Delete 2 check-ins" }),
    );
    expect(deleteMutate.mock.calls[0][0]).toMatchObject({
      reason_code: "OTHER",
      reason_text: "Builder's labourer",
    });
  });

  it("asks for a reason before deleting", async () => {
    renderDialog();
    await open();
    await userEvent.click(
      screen.getByRole("button", { name: "Delete 2 check-ins" }),
    );
    expect(deleteMutate).not.toHaveBeenCalled();
    expect(
      screen.getByText(
        "The check-ins were not deleted: no reason was chosen. Choose a reason and try again.",
      ),
    ).toBeInTheDocument();
  });

  it("is hidden from a user who cannot delete", () => {
    perms = new Set(["attendance_import.match"]);
    renderDialog();
    expect(
      screen.queryByRole("button", { name: "Not a sevadar: delete" }),
    ).toBeNull();
  });
});
