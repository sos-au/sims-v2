import { describe, expect, it } from "vitest";

import {
  familyFriendlyName,
  familyOptionLabel,
  householdDisplayLabel,
  surnameFromMembers,
} from "./family-utils";

describe("familyFriendlyName", () => {
  it("appends family to a surname", () => {
    expect(familyFriendlyName("Rana")).toBe("Rana family");
  });

  it("falls back when surname is missing", () => {
    expect(familyFriendlyName(null)).toBe("Unnamed family");
    expect(familyFriendlyName("  ")).toBe("Unnamed family");
  });
});

describe("surnameFromMembers", () => {
  it("picks the first non-empty last name", () => {
    expect(
      surnameFromMembers([
        { last_name: null },
        { last_name: "Rana" },
        { last_name: "Singh" },
      ]),
    ).toBe("Rana");
  });

  it("returns null when no surnames exist", () => {
    expect(surnameFromMembers([{ last_name: "" }, {}])).toBeNull();
  });
});

describe("householdDisplayLabel", () => {
  it("combines friendly name and FAM human ref", () => {
    expect(
      householdDisplayLabel({ surname: "Rana", humanRef: "FAM-HBA-000002" }),
    ).toBe("Rana family · FAM-HBA-000002");
  });

  it("shows only the human ref when surname is missing", () => {
    expect(
      householdDisplayLabel({ surname: null, humanRef: "FAM-HBA-000002" }),
    ).toBe("FAM-HBA-000002");
  });

  it("shows only the friendly name when human ref is missing", () => {
    expect(householdDisplayLabel({ surname: "Rana", humanRef: null })).toBe(
      "Rana family",
    );
  });

  it("returns null when neither is available", () => {
    expect(householdDisplayLabel({})).toBeNull();
  });
});

describe("familyOptionLabel", () => {
  it("shows active family member names before household location", () => {
    expect(
      familyOptionLabel({
        id: "family-1",
        human_ref: "FAM-MEL-000001",
        suburb: "Preston",
        sangat_count: 2,
        sevadar_count: 1,
        sangats: [
          {
            id: "member-1",
            first_name: "Asha",
            last_name: "Singh",
            is_sevadar: true,
          },
          {
            id: "member-2",
            first_name: "Raj",
            last_name: null,
            is_sevadar: false,
          },
        ],
      }),
    ).toBe("Asha Singh, Raj · Preston · 2 member(s) · FAM-MEL-000001");
  });

  it("uses safe labels when family has no names or suburb", () => {
    expect(
      familyOptionLabel({
        id: "family-2",
        human_ref: "FAM-MEL-000002",
        suburb: null,
        sangat_count: 0,
        sevadar_count: 0,
        sangats: [],
      }),
    ).toBe("Unnamed family · No suburb · 0 member(s) · FAM-MEL-000002");
  });
});
