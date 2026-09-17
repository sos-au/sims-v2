import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DuplicateReviewDialog } from "./duplicate-review-dialog";

afterEach(cleanup);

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
        submitted={{
          first_name: "Synthetic",
          last_name: "Candidate",
          suburb: "Richmond",
        }}
        centreId="centre-1"
        onOpenChange={vi.fn()}
        onConfirm={onConfirm}
      />,
    );

    expect(screen.getByText("Synthetic Centre")).toBeInTheDocument();
    expect(screen.getByText("90/100")).toBeInTheDocument();
    expect(screen.getByText(/Synthetic Contact/)).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Confirm separate" }),
    );
    expect(onConfirm).toHaveBeenCalledWith(
      expect.objectContaining({ action: "CREATE_SEPARATE", score: 90 }),
    );
  });

  it("can hide Email for the Sangat workflow", async () => {
    render(
      <DuplicateReviewDialog
        open
        candidate={candidate}
        submitted={{ first_name: "Submitted", last_name: "Candidate" }}
        centreId="centre-1"
        onOpenChange={vi.fn()}
        onConfirm={vi.fn()}
        showEmail={false}
      />,
    );

    expect(
      screen.queryByText("Email", { exact: true }),
    ).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Use existing" }));
    expect(screen.queryByLabelText("Email decision")).not.toBeInTheDocument();
  });
  it("keeps existing and submitted labels in every comparison row", () => {
    render(
      <DuplicateReviewDialog
        open
        candidate={candidate}
        submitted={{ first_name: "Submitted", last_name: "Candidate" }}
        centreId="centre-1"
        onOpenChange={vi.fn()}
        onConfirm={vi.fn()}
      />,
    );

    expect(screen.getAllByText("Existing", { exact: true })).toHaveLength(4);
    expect(screen.getAllByText("Submitted", { exact: true })).toHaveLength(4);
  });

  it("uses an explicit contact payload for submitted and existing emergency contacts", async () => {
    const onConfirm = vi.fn();
    render(
      <DuplicateReviewDialog
        open
        candidate={candidate}
        submitted={{
          first_name: "Synthetic",
          last_name: "Candidate",
          emergency_contacts: [{ name: "New Contact", phone: "0400555666" }],
        }}
        centreId="centre-1"
        onOpenChange={vi.fn()}
        onConfirm={onConfirm}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Use existing" }));
    await userEvent.selectOptions(
      screen.getByLabelText("Emergency contact Synthetic Contact decision"),
      "USE_SUBMITTED",
    );
    await userEvent.selectOptions(
      screen.getByLabelText("Emergency contact New Contact decision"),
      "USE_SUBMITTED",
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Confirm use existing" }),
    );

    expect(onConfirm).toHaveBeenCalledWith(
      expect.objectContaining({
        field_decisions: expect.objectContaining({
          emergency_contacts: [
            {
              contact: { name: "Synthetic Contact", phone: "0400333444" },
              decision: "USE_SUBMITTED",
            },
            {
              contact: { name: "New Contact", phone: "0400555666" },
              decision: "USE_SUBMITTED",
            },
          ],
        }),
      }),
    );
  });

  it("sends raw contact identities for underscore and casefold-sensitive names", async () => {
    const onConfirm = vi.fn();
    render(
      <DuplicateReviewDialog
        open
        candidate={{
          ...candidate,
          emergency_contacts: [{ name: "Alex_B", phone: "0400333444" }],
        }}
        submitted={{
          emergency_contacts: [{ name: "Straße", phone: "0400555666" }],
        }}
        centreId="centre-1"
        onOpenChange={vi.fn()}
        onConfirm={onConfirm}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Use existing" }));
    await userEvent.selectOptions(
      screen.getByLabelText("Emergency contact Alex_B decision"),
      "KEEP_EXISTING",
    );
    await userEvent.selectOptions(
      screen.getByLabelText("Emergency contact Straße decision"),
      "USE_SUBMITTED",
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Confirm use existing" }),
    );

    expect(onConfirm).toHaveBeenCalledWith(
      expect.objectContaining({
        field_decisions: expect.objectContaining({
          emergency_contacts: [
            {
              contact: { name: "Alex_B", phone: "0400333444" },
              decision: "KEEP_EXISTING",
            },
            {
              contact: { name: "Straße", phone: "0400555666" },
              decision: "USE_SUBMITTED",
            },
          ],
        }),
      }),
    );
  });

  it("opens per-field decisions from Use existing", async () => {
    render(
      <DuplicateReviewDialog
        open
        candidate={candidate}
        submitted={{
          first_name: "Submitted",
          last_name: "Candidate",
          mobile: "0400999888",
        }}
        centreId="centre-1"
        onOpenChange={vi.fn()}
        onConfirm={vi.fn()}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Use existing" }));
    expect(screen.getByLabelText("Mobile decision")).toBeInTheDocument();
    expect(screen.getByLabelText("Email decision")).toBeInTheDocument();
    expect(
      screen.getByLabelText("Emergency contact Synthetic Contact decision"),
    ).toBeInTheDocument();
    expect(screen.getByText("Confirm use existing")).toBeInTheDocument();
  });

  it("resets field decisions when the selected candidate changes", async () => {
    const secondCandidate = {
      ...candidate,
      candidate_id: "person-2",
      first_name: "Another",
      emergency_contacts: [{ name: "Different Contact", phone: "0400555666" }],
    };
    render(
      <DuplicateReviewDialog
        open
        candidate={candidate}
        candidates={[candidate, secondCandidate]}
        submitted={{ first_name: "Submitted", mobile: "0400999888" }}
        centreId="centre-1"
        onOpenChange={vi.fn()}
        onConfirm={vi.fn()}
      />,
    );

    await userEvent.click(screen.getByRole("button", { name: "Use existing" }));
    await userEvent.selectOptions(
      screen.getAllByLabelText("Mobile decision")[0],
      "USE_SUBMITTED",
    );
    await userEvent.selectOptions(
      screen.getByRole("combobox", { name: "Duplicate candidate" }),
      "person-2",
    );
    expect(screen.getAllByLabelText("Mobile decision")[0]).toHaveValue(
      "LEAVE_UNCHANGED",
    );
    expect(
      screen.getByLabelText("Emergency contact Different Contact decision"),
    ).toHaveValue("LEAVE_UNCHANGED");
  });
});
