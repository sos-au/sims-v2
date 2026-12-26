import { createRef } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Button } from "./button";
import { Input } from "./input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "./table";

afterEach(cleanup);

it("forwards native constraints, form data, input events and refs to the editable Material input", () => {
  const ref = createRef<HTMLInputElement>();
  const changed = vi.fn();
  render(
    <form aria-label="Profile">
      <label htmlFor="display-name">Name</label>
      <Input
        ref={ref}
        id="display-name"
        name="displayName"
        required
        minLength={3}
        onChange={changed}
      />
    </form>,
  );
  const input = screen.getByRole("textbox", { name: "Name" });
  expect(ref.current).toBe(input);
  expect(input).toBeRequired();
  expect(input).toHaveAttribute("minlength", "3");
  fireEvent.change(input, { target: { value: "Sample" } });
  expect(changed).toHaveBeenCalledOnce();
  expect(
    new FormData(screen.getByRole<HTMLFormElement>("form")).get("displayName"),
  ).toBe("Sample");
});

it("keeps native disabled and Base UI custom-render actions working", () => {
  const click = vi.fn();
  render(
    <>
      <Button disabled onClick={click}>
        Do not save
      </Button>
      <Button render={<a href="/settings" />} nativeButton={false}>
        Settings
      </Button>
    </>,
  );
  const disabled = screen.getByRole<HTMLButtonElement>("button", {
    name: "Do not save",
  });
  expect(disabled).toBeDisabled();
  disabled.click();
  expect(click).not.toHaveBeenCalled();
  const link = screen.getByText("Settings");
  expect(link.tagName).toBe("A");
  expect(link).toHaveAttribute("href", "/settings");
});

it("preserves table associations for screen readers", () => {
  render(
    <Table aria-label="Accounts">
      <TableHeader>
        <TableRow>
          <TableHead scope="col">Name</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        <TableRow>
          <TableCell>Sample operator</TableCell>
        </TableRow>
      </TableBody>
    </Table>,
  );
  expect(screen.getByRole("table", { name: "Accounts" })).toBeVisible();
  expect(screen.getByRole("columnheader", { name: "Name" })).toHaveAttribute(
    "scope",
    "col",
  );
  expect(screen.getByRole("cell", { name: "Sample operator" })).toBeVisible();
});
