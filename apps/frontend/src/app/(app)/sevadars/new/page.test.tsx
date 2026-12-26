import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import AddSevadarPage from "./page";

const register = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("sangat_id=fixture-person"),
  useRouter: () => ({ push: vi.fn() }),
}));
vi.mock("@/components/centre-context", () => ({
  useCentre: () => ({
    centreId: "fixture-centre",
    centre: { id: "fixture-centre", name: "Test centre" },
  }),
}));
vi.mock("@/lib/people-api", () => ({
  useRegisterSevadar: () => ({ mutate: register, isPending: false }),
  useLanguageCatalog: () => ({ data: [] }),
  useCertTypeCatalog: () => ({ data: [] }),
}));
vi.mock("@/lib/sangat-api", () => ({
  useSangat: () => ({
    data: {
      id: "fixture-person",
      first_name: "Test",
      last_name: "Applicant",
      gender: "FEMALE",
    },
  }),
  useFamilies: () => ({ data: [] }),
}));

afterEach(cleanup);
it("creates a waitlisted sevadar from a Sangat record with the labelled Material controls", () => {
  render(<AddSevadarPage />);
  expect(screen.getByLabelText(/First name/)).toHaveValue("Test");
  fireEvent.click(screen.getByRole("checkbox", { name: "Is initiated" }));
  fireEvent.click(
    screen.getByRole("checkbox", { name: "On the seva waitlist" }),
  );
  expect(screen.getByRole("combobox", { name: /Status/ })).toHaveValue(
    "Pipeline",
  );
  fireEvent.click(screen.getByRole("button", { name: "Create sevadar" }));
  expect(register).toHaveBeenCalledWith(
    expect.objectContaining({
      centre_id: "fixture-centre",
      sangat_id: "fixture-person",
      first_name: "Test",
      status: "Pipeline",
      is_initiated: true,
      on_waitlist: true,
    }),
    expect.any(Object),
  );
});
