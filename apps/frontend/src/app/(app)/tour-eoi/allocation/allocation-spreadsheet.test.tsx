import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  AllocationSpreadsheet,
  ReviewedAvailability,
} from "./allocation-spreadsheet";
const { download, preview, confirm } = vi.hoisted(() => ({
  download: vi.fn(),
  preview: vi.fn(),
  confirm: vi.fn(),
}));
vi.mock("@/lib/allocation-spreadsheet-api", () => ({
  downloadAllocationSpreadsheet: download,
  previewAllocationSpreadsheet: preview,
  useConfirmAllocationSpreadsheet: () => ({
    isPending: false,
    mutateAsync: confirm,
  }),
}));
const props = {
  host: "melbourne" as const,
  eventId: "event-a",
  eventName: "Example Tour",
  hasRows: true,
};
const file = new File(["example only"], "allocations.xlsx");
const change = {
  allocation_id: "p-1",
  display_name: "Example Applicant",
  area: "Maintenance",
  added_dates: ["2027-03-12"],
  removed_dates: ["2027-03-13"],
};
const result = { preview_token: "review-token-a", changes: [change] };
async function open() {
  fireEvent.click(
    screen.getByRole("button", { name: "Upload workbook (.xlsx)" }),
  );
  return within(
    await screen.findByRole("dialog", { name: "Review workbook changes" }),
  );
}
beforeEach(() => {
  vi.resetAllMocks();
  preview.mockResolvedValue(result);
  confirm.mockResolvedValue({ updated: 1 });
});
afterEach(cleanup);
it("downloads from the selected event only after a click", async () => {
  render(<AllocationSpreadsheet {...props} />);
  expect(
    screen.getByText(/master workbook and one workbook per area/i),
  ).toBeVisible();
  expect(download).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: "Download workbooks (.zip)" }),
  );
  await waitFor(() =>
    expect(download).toHaveBeenCalledWith(
      "melbourne",
      "event-a",
      expect.any(AbortSignal),
    ),
  );
  expect(preview).not.toHaveBeenCalled();
  expect(confirm).not.toHaveBeenCalled();
});
it("previews before saving the same file and token; date changes never mean removing the area", async () => {
  render(<AllocationSpreadsheet {...props} />);
  const dialog = await open();
  fireEvent.change(dialog.getByLabelText("Master or area workbook (.xlsx)"), {
    target: { files: [file] },
  });
  expect(preview).not.toHaveBeenCalled();
  expect(confirm).not.toHaveBeenCalled();
  fireEvent.click(dialog.getByRole("button", { name: "Preview changes" }));
  await dialog.findByText("Example Applicant");
  expect(preview).toHaveBeenCalledWith(
    "melbourne",
    "event-a",
    file,
    expect.any(AbortSignal),
  );
  const table = within(dialog.getByRole("table", { name: "Workbook changes" }));
  expect(table.getByRole("cell", { name: "Unchanged" })).toBeVisible();
  expect(table.queryByRole("row", { name: /Comment change for/ })).toBeNull();
  for (const text of ["Maintenance", "12 Mar 2027", "13 Mar 2027"])
    expect(table.getByText(text)).toBeVisible();
  expect(
    dialog.getByText(/no available dates keeps their area/i),
  ).toBeVisible();
  expect(confirm).not.toHaveBeenCalled();
  fireEvent.click(dialog.getByRole("button", { name: "Confirm changes" }));
  expect(await screen.findByRole("status")).toHaveTextContent(
    "Review saved for 1 allocation.",
  );
  expect(confirm).toHaveBeenCalledExactlyOnceWith({
    file,
    token: "review-token-a",
  });
});
it("accepts an individual area workbook and previews an overall-only change even when there are no date changes", async () => {
  preview.mockResolvedValueOnce({
    preview_token: "area-token",
    changes: [
      {
        ...change,
        tour_available_before: true,
        tour_available_after: false,
        added_dates: [],
        removed_dates: [],
      },
    ],
  });
  render(<AllocationSpreadsheet {...props} />);
  const dialog = await open();
  const workbook = new File(["synthetic"], "Maintenance.xlsx");
  const input = dialog.getByLabelText("Master or area workbook (.xlsx)");
  fireEvent.change(input, {
    target: { files: [new File(["archive"], "availability.zip")] },
  });
  expect(dialog.getByRole("alert")).toHaveTextContent(
    "extracted from this event’s ZIP",
  );
  expect(
    dialog.getByRole("button", { name: "Preview changes" }),
  ).toBeDisabled();
  expect(preview).not.toHaveBeenCalled();
  fireEvent.change(input, { target: { files: [workbook] } });
  fireEvent.click(dialog.getByRole("button", { name: "Preview changes" }));
  const table = within(
    await dialog.findByRole("table", { name: "Workbook changes" }),
  );
  expect(
    table.getByRole("columnheader", { name: "Overall tour availability" }),
  ).toBeVisible();
  expect(table.getByRole("cell", { name: "Yes → No" })).toBeVisible();
  expect(table.getAllByRole("cell", { name: "—" })).toHaveLength(2);
  expect(confirm).not.toHaveBeenCalled();
  fireEvent.click(dialog.getByRole("button", { name: "Confirm changes" }));
  await waitFor(() =>
    expect(confirm).toHaveBeenCalledExactlyOnceWith({
      file: workbook,
      token: "area-token",
    }),
  );
});
it.each([
  ["Comment added", "", "<b>Call after lunch</b>"],
  ["Comment updated", "Check later", "Available after lunch"],
  ["Comment cleared", "Available after lunch", ""],
])("previews a comment-only edit: %s", async (action, before, after) => {
  preview.mockResolvedValueOnce({
    preview_token: "comment-review",
    changes: [
      {
        ...change,
        comment_before: before,
        comment_after: after,
        added_dates: [],
        removed_dates: [],
        tour_available_before: null,
        tour_available_after: null,
      },
    ],
  });
  render(<AllocationSpreadsheet {...props} />);
  const dialog = await open();
  expect(dialog.getByText(/up to 500 characters/i)).toBeVisible();
  fireEvent.change(dialog.getByLabelText("Master or area workbook (.xlsx)"), {
    target: { files: [file] },
  });
  fireEvent.click(dialog.getByRole("button", { name: "Preview changes" }));
  const row = await dialog.findByRole("row", {
    name: "Comment change for Example Applicant, Maintenance",
  });
  expect(within(row).getByText(action)).toBeVisible();
  if (before) expect(row).toHaveTextContent(`Before: ${before}`);
  if (after) expect(row).toHaveTextContent(`After: ${after}`);
  expect(row.querySelector("b")).toBeNull();
  expect(confirm).not.toHaveBeenCalled();
  fireEvent.click(dialog.getByRole("button", { name: "Confirm changes" }));
  await waitFor(() =>
    expect(confirm).toHaveBeenCalledExactlyOnceWith({
      file,
      token: "comment-review",
    }),
  );
});
it("shows a first overall confirmation separately from the existing EOI dates", async () => {
  preview.mockResolvedValueOnce({
    preview_token: "first-review",
    changes: [
      {
        ...change,
        tour_available_before: null,
        tour_available_after: true,
      },
    ],
  });
  render(<AllocationSpreadsheet {...props} />);
  const dialog = await open();
  fireEvent.change(dialog.getByLabelText("Master or area workbook (.xlsx)"), {
    target: { files: [file] },
  });
  fireEvent.click(dialog.getByRole("button", { name: "Preview changes" }));
  expect(
    await dialog.findByRole("cell", { name: "Not yet confirmed → Yes" }),
  ).toBeVisible();
  expect(dialog.getByRole("cell", { name: "12 Mar 2027" })).toBeVisible();
  expect(confirm).not.toHaveBeenCalled();
});
it("discards previews on file replacement or closing and requires a fresh preview after a conflict", async () => {
  render(<AllocationSpreadsheet {...props} />);
  const dialog = await open();
  const input = dialog.getByLabelText("Master or area workbook (.xlsx)");
  const pick = (next: File) =>
    fireEvent.change(input, { target: { files: [next] } });
  pick(file);
  fireEvent.click(dialog.getByRole("button", { name: "Preview changes" }));
  await dialog.findByText("Example Applicant");
  pick(new File(["new workbook"], "second.xlsx"));
  expect(dialog.queryByRole("button", { name: "Confirm changes" })).toBeNull();
  expect(dialog.queryByText("Example Applicant")).toBeNull();
  fireEvent.click(dialog.getByRole("button", { name: "Preview changes" }));
  await dialog.findByText("Example Applicant");
  confirm.mockRejectedValueOnce({
    response: { status: 409, data: { detail: "Workbook is out of date." } },
  });
  fireEvent.click(dialog.getByRole("button", { name: "Confirm changes" }));
  expect(await dialog.findByRole("alert")).toBeVisible();
  expect(dialog.queryByRole("button", { name: "Confirm changes" })).toBeNull();
  expect(dialog.getByRole("button", { name: "Preview changes" })).toBeEnabled();
  fireEvent.click(dialog.getByRole("button", { name: "Cancel" }));
  expect((await open()).queryByText("Example Applicant")).toBeNull();
  expect(
    screen.getByRole("button", { name: "Preview changes" }),
  ).toBeDisabled();
});
it("stops previews when the screen switches events and never offers confirmation for an unchanged workbook", async () => {
  let resolve!: (value: typeof result) => void;
  preview.mockReturnValueOnce(
    new Promise((done) => {
      resolve = done;
    }),
  );
  const view = render(<AllocationSpreadsheet key="event-a" {...props} />);
  let dialog = await open();
  fireEvent.change(dialog.getByLabelText("Master or area workbook (.xlsx)"), {
    target: { files: [file] },
  });
  fireEvent.click(dialog.getByRole("button", { name: "Preview changes" }));
  const signal = preview.mock.lastCall?.[3] as AbortSignal;
  view.rerender(
    <AllocationSpreadsheet
      {...props}
      key="event-b"
      host="sydney"
      eventId="event-b"
      eventName="Other tour"
    />,
  );
  expect(signal.aborted).toBe(true);
  resolve(result);
  expect(screen.queryByRole("dialog")).toBeNull();
  dialog = await open();
  preview.mockResolvedValueOnce({ preview_token: "unused", changes: [] });
  fireEvent.change(dialog.getByLabelText("Master or area workbook (.xlsx)"), {
    target: { files: [file] },
  });
  fireEvent.click(dialog.getByRole("button", { name: "Preview changes" }));
  expect(await dialog.findByRole("status")).toHaveTextContent(
    "No changes to save",
  );
  expect(dialog.queryByRole("button", { name: "Confirm changes" })).toBeNull();
  expect(confirm).not.toHaveBeenCalled();
});
it("distinguishes not reviewed from a retained allocation with no available dates", () => {
  const view = render(<ReviewedAvailability dates={null} />);
  expect(screen.getByText("Not reviewed")).toBeVisible();
  view.rerender(
    <ReviewedAvailability dates={null} comment="<b>Call after lunch</b>" />,
  );
  fireEvent.click(screen.getByText("Reviewed · Comment"));
  const stored = screen.getByText("<b>Call after lunch</b>");
  expect(stored).toBeVisible();
  expect(stored.querySelector("b")).toBeNull();
  view.rerender(<ReviewedAvailability dates={null} tourAvailable={false} />);
  expect(screen.getByText("Reviewed · Tour: No")).toBeVisible();
  view.rerender(<ReviewedAvailability dates={{ "2027-03-12": false }} />);
  fireEvent.click(screen.getByText("Reviewed · No available dates"));
  expect(screen.getByText("12 Mar 2027: Unavailable")).toBeVisible();
  view.rerender(
    <ReviewedAvailability
      dates={{ "2027-03-12": false, "2027-03-13": true }}
    />,
  );
  expect(screen.getByText("Reviewed · 1 available date")).toBeVisible();
  expect(screen.getByText("13 Mar 2027: Available")).toBeVisible();
  view.rerender(
    <ReviewedAvailability
      dates={{ "2027-03-12": false }}
      tourAvailable={true}
    />,
  );
  expect(
    screen.getByText("Reviewed · Tour: Yes · No available dates"),
  ).toBeVisible();
});
