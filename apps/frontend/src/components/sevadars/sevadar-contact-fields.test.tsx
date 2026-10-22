import * as React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SevadarContactFields } from "./sevadar-contact-fields";
import { newContactRow, type ContactRow } from "@/lib/sevadar-contact-utils";

function renderFields(
  parentContacts: ContactRow[] = [
    newContactRow("PARENT"),
    newContactRow("PARENT"),
  ],
  otherContacts: ContactRow[] = [],
  parentRequired = true,
) {
  return render(
    <SevadarContactFields
      parentContacts={parentContacts}
      otherContacts={otherContacts}
      showParentContacts
      parentRequired={parentRequired}
      onParentChange={vi.fn()}
      onOtherChange={vi.fn()}
      onAddOther={vi.fn()}
      onRemoveOther={vi.fn()}
    />,
  );
}

describe("SevadarContactFields", () => {
  afterEach(() => cleanup());

  it("renders the two physical parent slots and the under-14 requirement", () => {
    renderFields();

    expect(
      screen.getByRole("heading", { name: "Parent/guardian contact details" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Parent/guardian 1")).toBeInTheDocument();
    expect(screen.getByText("Parent/guardian 2")).toBeInTheDocument();
    expect(screen.getByText("Required")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Parent/guardian 1 is required for an Active Sevadar under 14.",
      ),
    ).toBeInTheDocument();
  });

  it("does not offer parent relationships on a new other-contact row", async () => {
    const user = userEvent.setup({ delay: null });
    const onAddOther = vi.fn();
    render(
      <SevadarContactFields
        parentContacts={[newContactRow("PARENT"), newContactRow("PARENT")]}
        otherContacts={[newContactRow()]}
        showParentContacts={false}
        parentRequired={false}
        onParentChange={vi.fn()}
        onOtherChange={vi.fn()}
        onAddOther={onAddOther}
        onRemoveOther={vi.fn()}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Add other contact" }));
    expect(onAddOther).toHaveBeenCalledOnce();
    const relationship = screen.getByRole("combobox");
    expect(relationship).not.toHaveTextContent("Parent");
    expect(relationship).not.toHaveTextContent("Guardian");
  });

  it("keeps a saved parent relationship visible when it is an extra contact", () => {
    const guardian = {
      ...newContactRow("GUARDIAN"),
      name: "Guardian",
      phone: "0400000001",
    };
    renderFields(
      [newContactRow("PARENT"), newContactRow("PARENT")],
      [guardian],
      false,
    );

    expect(
      screen.getByRole("option", { name: "Guardian (saved record)" }),
    ).toBeInTheDocument();
  });
});
