import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Avatar, Badge, Field, ProgressBar, Toggle } from "./primitives";

afterEach(cleanup);

it("preserves native form labels and hidden identifiers", () => {
  render(
    <form>
      <Field label="Seva area">
        <select name="area" defaultValue="parking">
          <option value="parking">Parking</option>
        </select>
      </Field>
      <input type="hidden" name="source" value="fixture" />
    </form>,
  );
  const select = screen.getByRole("combobox", {
    name: "Seva area",
  }) as HTMLSelectElement;
  expect(select).toHaveValue("parking");
  expect(Object.fromEntries(new FormData(select.form!))).toEqual({
    area: "parking",
    source: "fixture",
  });
});

it("shows initials for a failed photo and retries a replacement URL", () => {
  const ui = (src: string) => <Avatar name="Test Applicant" src={src} />;
  const { rerender } = render(ui("/first.png"));
  fireEvent.error(screen.getByRole("img", { name: "Test Applicant" }));
  expect(screen.getByText("TA")).toBeVisible();
  rerender(ui("/second.png"));
  expect(screen.getByRole("img", { name: "Test Applicant" })).toHaveAttribute(
    "src",
    new URL("/second.png", window.location.href).href,
  );
});

it("exposes the status, progress and switch without relying on colour", () => {
  const change = vi.fn();
  render(
    <>
      <Badge kind="ok">Allocated</Badge>
      <ProgressBar value={3} max={4} />
      <Toggle label="Include guests" on={false} onChange={change} />
    </>,
  );
  expect(screen.getByText("Allocated")).toBeVisible();
  expect(screen.getByRole("progressbar", { name: "Progress" })).toHaveAttribute(
    "aria-valuenow",
    "75",
  );
  fireEvent.click(screen.getByLabelText("Include guests"));
  expect(change).toHaveBeenCalledWith(true);
});
