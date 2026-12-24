import { describe, expect, it } from "vitest";
import { permissionModuleLabel } from "./permission-module-label";

describe("permissionModuleLabel", () => {
  it("title-cases module names", () => {
    expect(permissionModuleLabel("temporary_profile")).toBe(
      "Temporary Profile",
    );
  });

  it("keeps the apostrophe in Today's Count", () => {
    expect(permissionModuleLabel("todays_count")).toBe("Today's Count");
  });
});
