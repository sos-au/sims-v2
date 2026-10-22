import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

afterEach(cleanup);
import { ReportChart } from "@/components/reports/report-chart";
import type { QueryRunResult } from "@/lib/reports-dashboard-api";

function result(
  columns: string[],
  rows: unknown[][],
  rowCount?: number,
): QueryRunResult {
  return {
    columns,
    rows,
    row_count: rowCount ?? rows.length,
    truncated: false,
  };
}

describe("ReportChart", () => {
  it("renders a table with headers and rows", () => {
    render(
      <ReportChart
        result={result(
          ["centre", "sevadars"],
          [
            ["Sydney", 12],
            ["Melbourne", 9],
          ],
        )}
        chartType="table"
      />,
    );
    expect(screen.getByText("centre")).toBeInTheDocument();
    expect(screen.getByText("Sydney")).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();
  });

  it("shows the capped-rows caption when sliced", () => {
    render(
      <ReportChart
        result={result(
          ["a", "b"],
          [
            ["x", 1],
            ["y", 2],
          ],
          10,
        )}
        chartType="table"
        maxRows={2}
      />,
    );
    expect(screen.getByText("Showing 2 of 10 rows")).toBeInTheDocument();
  });

  it("renders bars with values and a caption", () => {
    render(
      <ReportChart
        result={result(
          ["area", "count"],
          [
            ["Langar", 64],
            ["Parking", 51],
          ],
        )}
        chartType="bar"
      />,
    );
    expect(screen.getByText("count by area")).toBeInTheDocument();
    expect(screen.getByText("64")).toBeInTheDocument();
    expect(screen.getByText("Langar")).toBeInTheDocument();
  });

  it("explains when a chart cannot be drawn", () => {
    render(<ReportChart result={result(["only"], [["x"]])} chartType="bar" />);
    expect(
      screen.getByText(/Charts need a label column and a number column/),
    ).toBeInTheDocument();
  });

  it("explains when the value column is not numeric", () => {
    render(
      <ReportChart
        result={result(["a", "b"], [["x", "lots"]])}
        chartType="pie"
      />,
    );
    expect(
      screen.getByText(/Charts need a label column and a number column/),
    ).toBeInTheDocument();
  });

  it("renders a donut with total and legend percentages", () => {
    render(
      <ReportChart
        result={result(
          ["gender", "n"],
          [
            ["F", 98],
            ["M", 80],
          ],
        )}
        chartType="pie"
      />,
    );
    expect(screen.getByText("178")).toBeInTheDocument();
    expect(screen.getByText("total")).toBeInTheDocument();
    expect(screen.getByText("55%")).toBeInTheDocument();
    expect(screen.getByText("45%")).toBeInTheDocument();
  });

  it("renders a line chart with month labels", () => {
    const { container } = render(
      <ReportChart
        result={result(
          ["month", "n"],
          [
            ["2026-01", 10],
            ["2026-02", 20],
            ["2026-03", 15],
          ],
        )}
        chartType="line"
      />,
    );
    expect(screen.getByText("n by month")).toBeInTheDocument();
    expect(screen.getByText("Jan")).toBeInTheDocument();
    expect(container.querySelector("polyline")).not.toBeNull();
    expect(container.querySelectorAll("circle").length).toBe(3);
  });

  it("handles an empty result", () => {
    render(<ReportChart result={result(["a", "b"], [])} chartType="table" />);
    expect(screen.getByText("No rows returned.")).toBeInTheDocument();
  });
});
