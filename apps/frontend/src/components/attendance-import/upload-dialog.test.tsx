import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { UploadDialog } from "./upload-dialog";

const uploadMutate = vi.fn();
let perms = new Set(["attendance_import.upload"]);

vi.mock("@/lib/hooks/use-current-user", () => ({
  useCurrentUser: () => ({
    isLoading: false,
    canInCentre: (p: string | string[]) => [p].flat().some((x) => perms.has(x)),
  }),
}));

vi.mock("@/lib/attendance-intake-api", () => ({
  useCreateAttendanceImport: () => ({
    mutate: uploadMutate,
    isPending: false,
  }),
}));

afterEach(() => {
  cleanup();
  uploadMutate.mockReset();
  perms = new Set(["attendance_import.upload"]);
});

const summary = {
  rows_in_file: 5000,
  added: 4200,
  already_in_sims: 600,
  already_in_queue: 150,
  duplicates_in_file: 50,
  unreadable: 0,
};

async function openDialog(onUploaded = vi.fn()) {
  render(<UploadDialog centreId="c-1" onUploaded={onUploaded} />);
  await userEvent.click(screen.getByRole("button", { name: "Upload file" }));
  return onUploaded;
}

describe("UploadDialog", () => {
  it("has no source revision field", async () => {
    await openDialog();
    expect(screen.queryByText(/source revision/i)).toBeNull();
    expect(screen.queryByLabelText(/source revision/i)).toBeNull();
    expect(
      screen.getByRole("button", { name: "Download CSV template" }),
    ).toBeInTheDocument();
  });

  it("uploads the chosen file and states the result exactly", async () => {
    uploadMutate.mockImplementation((_body, options) =>
      options.onSuccess({ summary }),
    );
    const onUploaded = await openDialog();
    const file = new File(["ID,first name\n"], "march.csv", {
      type: "text/csv",
    });
    await userEvent.upload(screen.getByLabelText("Choose a CSV file"), file);
    await userEvent.click(screen.getByRole("button", { name: "Upload" }));
    expect(uploadMutate.mock.calls[0][0]).toEqual({
      centre_id: "c-1",
      file,
    });
    const sentence =
      "5,000 check-ins in the file. 4,200 added to the queue. 600 already in SIMS. 150 already in the queue. 50 repeated inside the file. 0 could not be read.";
    expect(screen.getByText(sentence)).toBeInTheDocument();
    expect(onUploaded).toHaveBeenCalledWith(sentence);
  });

  it("names the action, the reason and the fix when refused", async () => {
    uploadMutate.mockImplementation((_body, options) =>
      options.onError({
        response: {
          status: 415,
          data: { detail: "Attendance import must be a CSV file" },
        },
      }),
    );
    await openDialog();
    const file = new File(["x"], "march.csv", { type: "text/csv" });
    await userEvent.upload(screen.getByLabelText("Choose a CSV file"), file);
    await userEvent.click(screen.getByRole("button", { name: "Upload" }));
    expect(screen.getByText("The file was not uploaded")).toBeInTheDocument();
    expect(
      screen.getByText("Attendance import must be a CSV file"),
    ).toBeInTheDocument();
  });

  it("is hidden from a user who cannot upload", () => {
    perms = new Set(["attendance_import.read"]);
    render(<UploadDialog centreId="c-1" onUploaded={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Upload file" })).toBeNull();
  });
});
