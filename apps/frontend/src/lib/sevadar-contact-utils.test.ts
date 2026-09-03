import { describe, expect, it } from "vitest";
import {
  buildEmergencyContactPayload,
  hasContactContent,
  newContactRow,
  parentContactError,
  splitParentContacts,
  type ContactRow,
} from "@/lib/sevadar-contact-utils";

describe("Sevadar parent contact workflow", () => {
  it("puts the first two parent or guardian contacts in fixed slots", () => {
    const result = splitParentContacts([
      {
        name: "Parent One",
        phone: "0400000001",
        relationship: "PARENT",
        is_primary: true,
      },
      {
        name: "Friend",
        phone: "0400000002",
        relationship: "FRIEND",
        is_primary: false,
      },
      {
        name: "Guardian Two",
        phone: "0400000003",
        relationship: "GUARDIAN",
        is_primary: false,
      },
      {
        name: "Parent Three",
        phone: "0400000004",
        relationship: "PARENT",
        is_primary: false,
      },
    ]);

    expect(result.parentContacts).toHaveLength(2);
    expect(result.parentContacts.map((row) => row.name)).toEqual([
      "Parent One",
      "Guardian Two",
    ]);
    expect(result.otherContacts.map((row) => row.name)).toEqual([
      "Friend",
      "Parent Three",
    ]);
  });

  it("requires a complete first parent row for an active under-14 Sevadar", () => {
    const blank = newContactRow("PARENT");
    const partial: ContactRow = { ...blank, name: "Parent One" };

    expect(parentContactError(blank, true)).toBe(
      "Parent/guardian 1 is required for an Active Sevadar under 14.",
    );
    expect(parentContactError(partial, false)).toBe(
      "Enter both a name and phone number.",
    );
    expect(parentContactError(blank, false)).toBeNull();
  });

  it("serialises completed parent and other rows without blank placeholders", () => {
    const rows = [
      { ...newContactRow("PARENT"), name: "Parent One", phone: "0400000001" },
      newContactRow("PARENT"),
      { ...newContactRow("FRIEND"), name: "Friend", phone: "0400000002" },
    ];

    expect(buildEmergencyContactPayload(rows)).toEqual([
      {
        name: "Parent One",
        phone: "0400000001",
        relationship: "PARENT",
        is_primary: false,
      },
      {
        name: "Friend",
        phone: "0400000002",
        relationship: "FRIEND",
        is_primary: false,
      },
    ]);
    expect(hasContactContent(rows[1])).toBe(false);
  });
});
