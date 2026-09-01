import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PersonDeleteDialog } from "./person-delete-dialog";

const mutate = vi.fn();
const reset = vi.fn();
const refetch = vi.fn();
let preflightState = {
  data: {
    subject_type: "SEVADAR",
    subject_id: "sevadar-1",
    centre_id: "centre-1",
    groups: [{ key: "files", count: 2, details: [] }],
    blockers: [],
    required_confirmations: [],
    review_request_id: null,
  },
  isPending: false,
  isError: false,
};
vi.mock("@/lib/person-deletion-api", () => ({
  PERSON_DELETION_REASONS: ["DATA_CORRECTION"],
  usePersonDeletionPreflight: () => ({ ...preflightState, refetch }),
  useDeletePerson: () => ({ mutate, reset, isPending: false, error: null }),
  useRetryPersonDeletion: () => ({ mutate: vi.fn(), reset, isPending: false, error: null }),
}));

afterEach(() => {
  cleanup();
  mutate.mockReset();
  refetch.mockReset();
  preflightState = {
    data: {
      subject_type: "SEVADAR",
      subject_id: "sevadar-1",
      centre_id: "centre-1",
      groups: [{ key: "files", count: 2, details: [] }],
      blockers: [],
      required_confirmations: [],
      review_request_id: null,
    },
    isPending: false,
    isError: false,
  };
});

describe("PersonDeleteDialog", () => {
  it("shows grouped counts and submits an explicit confirmation", async () => {
    render(<PersonDeleteDialog open type="SEVADAR" personId="sevadar-1" onOpenChange={vi.fn()} />);
    expect(screen.getByText("files: 2")).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText(/permanently deletes/i));
    await userEvent.selectOptions(screen.getByLabelText("Reason"), "DATA_CORRECTION");
    await userEvent.click(screen.getByRole("button", { name: "Delete permanently" }));
    expect(mutate).toHaveBeenCalledWith(expect.objectContaining({ type: "SEVADAR", id: "sevadar-1" }), expect.anything());
  });
  it("offers a retry action when preflight fails", async () => {
    preflightState = { data: undefined, isPending: false, isError: true };
    render(<PersonDeleteDialog open type="SEVADAR" personId="sevadar-1" onOpenChange={vi.fn()} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Retry preflight");
    await userEvent.click(screen.getByRole("button", { name: "Retry preflight" }));
    expect(refetch).toHaveBeenCalledOnce();
  });
});
