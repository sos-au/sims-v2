import { expect, it } from "vitest";
import { allocationSubAreaOptions } from "./area-path";

it("uses distinct target IDs and shows a parent only when names would be ambiguous", () => {
  expect(
    allocationSubAreaOptions([
      { id: "v", label: "Tour / Transport / Vans", sub_area_name: "Vans" },
      { id: "sb", label: "Sunday / Transport / Buses" },
      { id: "tb", label: "Tour / Transport / Buses", sub_area_name: "Buses" },
    ]),
  ).toEqual([
    ["sb", "Buses (Sunday / Transport)"],
    ["tb", "Buses (Tour / Transport)"],
    ["v", "Vans"],
  ]);
});

it("preserves slashes in leaf names and includes saved, retired targets once", () => {
  const historical = {
    target_id: "h",
    target_label: "Tour / Cleaning / Hall / Kitchen",
  };
  expect(
    allocationSubAreaOptions(
      [
        {
          id: "live",
          label: "Tour / Front / Info",
          sub_area_name: "Front / Info",
        },
      ],
      [
        historical,
        historical,
        { target_id: "live", target_label: "An older label" },
      ],
    ),
  ).toEqual([
    ["live", "Front / Info"],
    ["h", "Hall / Kitchen (retired)"],
  ]);
});
