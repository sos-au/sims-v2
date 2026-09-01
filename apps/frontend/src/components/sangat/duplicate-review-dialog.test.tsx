import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DuplicateReviewDialog } from "./duplicate-review-dialog";

const candidate = {
  candidate_id: "person-1",
  first_name: "Synthetic",
  last_name: "Candidate",
  mobile: "0400111222",
  email: "person@example.invalid",
  centre_id: "centre-1",
  centre_name: "Synthetic Centre",
  suburb: "Richmond",
  emergency_contacts: [{ name: "Synthetic Contact", phone: "0400333444" }],
  score: 90,
  reasons: ["name_phonetic", "mobile_exact"],
};

describe("DuplicateReviewDialog", () => {
  it("shows full comparison and separate confirmation", async () => {
    const onConfirm = vi.fn();
    render(
      <DuplicateReviewDialog
        open
        candidate={candidate}
        submitted={{ first_name: "Synthetic", last_name: "Candidate", suburb: "Richmond" }}
        centreId="centre-1"
        onOpenChange={vi.fn()}
        onConfirm={onConfirm}
      />,
    );

    expect(screen.getByText("Synthetic Centre")).toBeInTheDocument();
    expect(screen.getByText("90/100")).toBeInTheDocument();
    expect(screen.getByText(/Synthetic Contact/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Confirm separate" }));
    expect(onConfirm).toHaveBeenCalledWith(expect.objectContaining({ action: "CREATE_SEPARATE", score: 90 }));
  });

  it("opens per-field decisions from Use existing", async () => {
    render(
      <DuplicateReviewDialog
        open
        candidate={candidate}
        submitted={{ first_name: "Submitted", last_name: "Candidate", mobile: "0400999888" }}
        centreId="centre-1"
        onOpenChange={vi.fn()}
        onConfirm={vi.fn()}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Use existing" }));
    expect(screen.getByLabelText("Mobile decision")).toBeInTheDocument();
    expect(screen.getByLabelText("Email decision")).toBeInTheDocument();
    expect(screen.getByLabelText("Emergency contact Synthetic Contact decision")).toBeInTheDocument();
    expect(screen.getByText("Confirm use existing")).toBeInTheDocument();
  });
});
