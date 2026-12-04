import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { PersonDeletionPreflight } from "@/lib/person-deletion-api";
import { PersonDeleteDialog } from "./person-delete-dialog";

const mutate = vi.fn();
const reset = vi.fn();
const refetch = vi.fn();
const resolveMutate = vi.fn();
let isNational = true;
let resolveState = {
  mutate: resolveMutate,
  isPending: false,
  isError: false,
  error: null as Error | null,
};
type PreflightState = {
  data: PersonDeletionPreflight | undefined;
  isPending: boolean;
  isError: boolean;
};
let preflightState: PreflightState = {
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
let deletionState = {
  mutate,
  reset,
  isPending: false,
  error: null as Error | null,
};
vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({ isNational, can: () => true, isLoading: false }),
}));

vi.mock("@/lib/person-deletion-api", () => ({
  PERSON_DELETION_REASONS: ["DATA_CORRECTION"],
  useResolveDeletionReview: () => resolveState,
  usePersonDeletionPreflight: () => ({ ...preflightState, refetch }),
  useDeletePerson: () => deletionState,
  useRetryPersonDeletion: () => ({
    mutate: vi.fn(),
    reset,
    isPending: false,
    error: null,
  }),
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
  deletionState = { mutate, reset, isPending: false, error: null };
  resolveMutate.mockReset();
  isNational = true;
  resolveState = {
    mutate: resolveMutate,
    isPending: false,
    isError: false,
    error: null,
  };
});

describe("PersonDeleteDialog", () => {
  it("lists detail rows by field name without record IDs", () => {
    preflightState.data!.groups = [
      {
        key: "seva_resources",
        count: 1,
        details: [
          {
            id: "4f1c9a2e-0000-4000-8000-000000000001",
            status: "ACTIVE",
            event: "Satsang Ghar",
            legacy_id: "4f1c9a2e-0000-4000-8000-000000000002",
          },
        ],
      },
    ];
    render(
      <PersonDeleteDialog
        open
        type="SEVADAR"
        personId="sevadar-1"
        onOpenChange={vi.fn()}
      />,
    );
    expect(screen.getByText("Seva resources: 1")).toBeInTheDocument();
    expect(
      screen.getByText("Status: ACTIVE — Event: Satsang Ghar"),
    ).toBeInTheDocument();
    expect(screen.queryByText(/4f1c9a2e/)).toBeNull();
  });

  it("shows grouped counts and submits an explicit confirmation", async () => {
    render(
      <PersonDeleteDialog
        open
        type="SEVADAR"
        personId="sevadar-1"
        onOpenChange={vi.fn()}
      />,
    );
    expect(screen.getByText("Files: 2")).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText(/permanently deletes/i));
    await userEvent.selectOptions(
      screen.getByLabelText("Reason"),
      "DATA_CORRECTION",
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Delete permanently" }),
    );
    expect(mutate).toHaveBeenCalledWith(
      expect.objectContaining({ type: "SEVADAR", id: "sevadar-1" }),
      expect.anything(),
    );
  });
  it("offers a retry action when preflight fails", async () => {
    preflightState = { data: undefined, isPending: false, isError: true };
    render(
      <PersonDeleteDialog
        open
        type="SEVADAR"
        personId="sevadar-1"
        onOpenChange={vi.fn()}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Retry preflight");
    await userEvent.click(
      screen.getByRole("button", { name: "Retry preflight" }),
    );
    expect(refetch).toHaveBeenCalledOnce();
  });
  it("offers deletion retry when no purge operation was created", async () => {
    deletionState = {
      mutate,
      reset,
      isPending: false,
      error: new Error("deletion failed"),
    };
    render(
      <PersonDeleteDialog
        open
        type="SEVADAR"
        personId="sevadar-1"
        onOpenChange={vi.fn()}
      />,
    );
    await userEvent.click(screen.getByLabelText(/permanently deletes/i));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Retry the deletion request",
    );
    expect(
      screen.getByRole("button", { name: "Retry deletion" }),
    ).toBeInTheDocument();
  });

  it("lets a national administrator clear a pending duplicate review", async () => {
    const user = userEvent.setup({ delay: null });
    preflightState.data = {
      ...preflightState.data!,
      review_request_id: "review-1",
      review_request_status: "PENDING",
      blockers: [
        {
          code: "CROSS_CENTRE_DUPLICATE",
          message:
            "National Admin review is required for a cross-centre duplicate.",
          details: [],
        },
      ],
    };
    render(
      <PersonDeleteDialog
        open
        type="SEVADAR"
        personId="sevadar-1"
        onOpenChange={vi.fn()}
      />,
    );

    await user.click(
      screen.getByRole("button", { name: /mark review resolved/i }),
    );

    expect(resolveMutate).toHaveBeenCalledWith(
      { reviewId: "review-1", action: "PERSON_DELETE_REVIEW_RESOLVED" },
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );
  });

  it("tells a centre administrator who has to clear the review", () => {
    isNational = false;
    preflightState.data = {
      ...preflightState.data!,
      review_request_id: "review-1",
      review_request_status: "PENDING",
    };
    render(
      <PersonDeleteDialog
        open
        type="SEVADAR"
        personId="sevadar-1"
        onOpenChange={vi.fn()}
      />,
    );

    expect(
      screen.queryByRole("button", { name: /mark review resolved/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(/national administrator has to clear this review/i),
    ).toBeInTheDocument();
  });

  it("offers nothing once the review is resolved", () => {
    preflightState.data = {
      ...preflightState.data!,
      review_request_id: "review-1",
      review_request_status: "RESOLVED",
    };
    render(
      <PersonDeleteDialog
        open
        type="SEVADAR"
        personId="sevadar-1"
        onOpenChange={vi.fn()}
      />,
    );

    expect(
      screen.queryByRole("button", { name: /mark review resolved/i }),
    ).not.toBeInTheDocument();
  });
});
