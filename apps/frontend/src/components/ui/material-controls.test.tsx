import { createRef } from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { ActionButton, FormSurface, NavigationTile } from "./material-controls";

afterEach(cleanup);

it("keeps form actions native, including implicit submit and explicit non-submit", async () => {
  const user = userEvent.setup();
  const submit = vi.fn((event: React.FormEvent) => event.preventDefault());
  const save = createRef<HTMLButtonElement>();
  render(
    <FormSurface aria-label="Edit record" onSubmit={submit}>
      <ActionButton type="button">Preview</ActionButton>
      <ActionButton ref={save} className="btn btn-primary">
        Save
      </ActionButton>
      <ActionButton disabled className="btn btn-danger">
        Delete
      </ActionButton>
    </FormSurface>,
  );
  await user.click(screen.getByRole("button", { name: "Preview" }));
  await user.click(screen.getByRole("button", { name: "Delete" }));
  expect(submit).not.toHaveBeenCalled();
  expect(save.current).toBe(screen.getByRole("button", { name: "Save" }));
  await user.click(save.current!);
  expect(submit).toHaveBeenCalledOnce();
});

it("keeps hub navigation a real link", () => {
  render(
    <NavigationTile href="/reports/attendance">
      Attendance report
    </NavigationTile>,
  );
  const tile = screen.getByRole("link", { name: "Attendance report" });
  expect(tile).toHaveAttribute("href", "/reports/attendance");
  expect(tile).not.toHaveAttribute("role", "button");
});
