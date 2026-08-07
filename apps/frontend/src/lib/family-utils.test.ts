import { describe, expect, it } from "vitest";

import { familyOptionLabel } from "./family-utils";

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
