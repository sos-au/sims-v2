import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Exclusions } from "./exclusions";

vi.mock("@/lib/api", () => ({
  default: {
    get: async () => ({
      data: [
        { id: "u", name: "Ushering" },
        { id: "in", name: "Inside", parent_id: "u" },
        { id: "out", name: "Outside", parent_id: "u" },
        { id: "p", name: "Parking" },
      ],
    }),
  },
}));
afterEach(cleanup);
function Settings() {
  const [ids, change] = useState<string[]>([]);
  return (
    <>
      <Exclusions base="/tour" scope="test" excluded={ids} change={change} />
      <output>{ids.join(",")}</output>
    </>
  );
}
it("excludes a sub-area or its parent without losing selections hidden by search", async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Settings />
    </QueryClientProvider>,
  );
  fireEvent.click(await screen.findByText("Parking"));
  fireEvent.change(screen.getByRole("searchbox"), {
    target: { value: "inside" },
  });
  expect(screen.queryByText("Outside")).toBeNull();
  fireEvent.click(screen.getByText("Inside"));
  expect(screen.getByRole("status").textContent).toBe("p,in");
  fireEvent.click(screen.getByRole("checkbox", { name: /Ushering/ }));
  expect(screen.getByRole("status").textContent).toBe("p,u");
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "" } });
  const outside = screen.getByRole("checkbox", {
    name: "Outside",
  }) as HTMLInputElement;
  expect(outside.checked && outside.disabled).toBe(true);
  fireEvent.click(screen.getByText("Clear exclusions"));
  expect(outside.checked || outside.disabled).toBe(false);
});
