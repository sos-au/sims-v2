import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(cleanup);
import { plainQueryError } from "@/lib/query-errors";
import { SqlEditor } from "@/components/reports/sql-editor";

describe("plainQueryError", () => {
  it("maps the SELECT-only guard", () => {
    expect(plainQueryError("Only SELECT statements are allowed.")).toContain(
      "Only SELECT queries can run here",
    );
  });

  it("maps unknown tables with the quoted name", () => {
    expect(plainQueryError("Query error: no such table: user")).toBe(
      "There is no table called “user”. Check Tables for the names you can query.",
    );
  });

  it("maps unknown columns", () => {
    expect(plainQueryError("Query error: no such column: foo")).toContain(
      "There is no column called “foo”",
    );
  });

  it("strips the Query error prefix from other errors", () => {
    expect(plainQueryError('Query error: near "FROM": syntax error')).toBe(
      'near "FROM": syntax error',
    );
  });
});

describe("SqlEditor", () => {
  it("renders a line-number gutter with at least 10 lines", () => {
    const { container } = render(
      <SqlEditor value={"SELECT 1"} onChange={() => {}} />,
    );
    const gutter = container.querySelector(".rpt-sql-gutter");
    expect(gutter?.textContent).toContain("10");
  });

  it("runs on Ctrl+Enter", async () => {
    const user = userEvent.setup();
    const onRun = vi.fn();
    render(<SqlEditor value="SELECT 1" onChange={() => {}} onRun={onRun} />);
    const textarea = screen.getByLabelText("SQL query");
    await user.click(textarea);
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(onRun).toHaveBeenCalledTimes(1);
  });
});
