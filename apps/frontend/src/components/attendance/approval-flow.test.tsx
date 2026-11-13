import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Sevadar } from "@/lib/api-types";
import { feedback } from "@/lib/feedback";
import { CheckInButton } from "./check-in-button";
import { ManualAttendance } from "./manual-attendance";

const recordMutate = vi.fn();
const reviewMutate = vi.fn();

vi.mock("@/lib/attendance-api", () => ({
  useRecordAttendance: () => ({ mutate: recordMutate, isPending: false }),
  useAttendanceToday: () => ({ data: { status: "NONE" } }),
  useCheckoutAttendance: () => ({ mutate: vi.fn(), isPending: false }),
}));
vi.mock("@/lib/people-api", () => ({
  useSevadars: () => ({ data: { items: [sevadar] }, isFetching: false }),
}));
vi.mock("@/lib/attendance-review-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/attendance-review-api")>()),
  useSubmitReviewEntry: () => ({ mutate: reviewMutate, isPending: false }),
}));

const sevadar = {
  id: "sevadar-1",
  first_name: "Asha",
  last_name: "Singh",
  mobile: "0400111222",
  email: "asha@example.invalid",
  status: "Active",
  current_seva: null,
  photo_url: null,
} as unknown as Sevadar;

const detail = {
  code: "ATTENDANCE_REVIEW_REQUIRED",
  message: "Needs approval.",
  back_dated: true,
  over_daily_cap: true,
  days_back: 12,
  max_days_back: 10,
  max_entries_per_day: 7,
};
const reviewError = { response: { status: 409, data: { detail } } };

afterEach(() => {
  cleanup();
  recordMutate.mockReset();
  reviewMutate.mockReset();
  vi.restoreAllMocks();
});

async function fillCard(user: ReturnType<typeof userEvent.setup>) {
  render(<ManualAttendance centreId="centre-1" />);
  await user.type(
    screen.getByRole("textbox", { name: "Search sevadar" }),
    "Asha",
  );
  await user.click(screen.getByRole("button", { name: "Select" }));
  fireEvent.change(screen.getByLabelText("Check-in date"), {
    target: { value: "2000-01-01" },
  });
  fireEvent.change(screen.getByLabelText("Check-in time"), {
    target: { value: "09:00" },
  });
  recordMutate.mockImplementation((_b, o) => o.onError(reviewError));
  await user.click(
    screen.getByRole("button", { name: "Add Manual Attendance" }),
  );
}

describe("manual card approval flow", () => {
  it("opens the dialog on a review-required refusal, not a generic error", async () => {
    const user = userEvent.setup({ delay: null });
    const errorFrom = vi.spyOn(feedback, "errorFrom");
    await fillCard(user);
    expect(
      screen.getByRole("dialog", { name: "Approval needed" }),
    ).toBeVisible();
    expect(
      screen.getByText("You have already added 7 manual records today."),
    ).toBeVisible();
    expect(errorFrom).not.toHaveBeenCalled();
  });

  it("sends the entry with the reason, shows success and resets the form", async () => {
    const user = userEvent.setup({ delay: null });
    const success = vi.spyOn(feedback, "success");
    reviewMutate.mockImplementation((_b, o) => o.onSuccess());
    await fillCard(user);
    await user.type(
      screen.getByLabelText("Reason for the approver"),
      "Forgot to log it",
    );
    await user.click(screen.getByRole("button", { name: "Send for approval" }));
    expect(reviewMutate).toHaveBeenCalledWith(
      { start_time: "2000-01-01T09:00:00", reason: "Forgot to log it" },
      expect.anything(),
    );
    expect(success).toHaveBeenCalledWith(
      "Sent for approval. It will show on the profile after an approver approves it.",
    );
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("textbox", { name: "Search sevadar" })).toHaveValue(
      "",
    );
  });

  it("returns focus to the add button after Cancel", async () => {
    const user = userEvent.setup({ delay: null });
    await fillCard(user);
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Add Manual Attendance" }),
      ).toHaveFocus(),
    );
  });

  it("keeps the form values on Cancel", async () => {
    const user = userEvent.setup({ delay: null });
    await fillCard(user);
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByLabelText("Check-in date")).toHaveValue("2000-01-01");
    expect(screen.getByLabelText("Check-in time")).toHaveValue("09:00");
  });

  it("shows the refusal in the dialog and keeps the typed reason", async () => {
    const user = userEvent.setup({ delay: null });
    const message =
      "Send for approval cannot be completed because this record no longer needs approval. Close this message and save the record again.";
    reviewMutate.mockImplementation((_b, o) =>
      o.onError({ response: { status: 409, data: { detail: message } } }),
    );
    await fillCard(user);
    await user.type(
      screen.getByLabelText("Reason for the approver"),
      "Forgot to log it",
    );
    await user.click(screen.getByRole("button", { name: "Send for approval" }));
    expect(screen.getByRole("alert")).toHaveTextContent(message);
    expect(screen.getByLabelText("Reason for the approver")).toHaveValue(
      "Forgot to log it",
    );
  });

  it("sends once when Send for approval is double clicked", async () => {
    const user = userEvent.setup({ delay: null });
    await fillCard(user);
    await user.type(
      screen.getByLabelText("Reason for the approver"),
      "Forgot to log it",
    );
    await user.dblClick(
      screen.getByRole("button", { name: "Send for approval" }),
    );
    expect(reviewMutate).toHaveBeenCalledTimes(1);
  });

  it("keeps today's behaviour for other errors", async () => {
    const user = userEvent.setup({ delay: null });
    const errorFrom = vi
      .spyOn(feedback, "errorFrom")
      .mockReturnValue({ description: "Try again." } as never);
    render(<ManualAttendance centreId="centre-1" />);
    await user.type(
      screen.getByRole("textbox", { name: "Search sevadar" }),
      "Asha",
    );
    await user.click(screen.getByRole("button", { name: "Select" }));
    fireEvent.change(screen.getByLabelText("Check-in date"), {
      target: { value: "2000-01-01" },
    });
    fireEvent.change(screen.getByLabelText("Check-in time"), {
      target: { value: "09:00" },
    });
    recordMutate.mockImplementation((_b, o) =>
      o.onError({ response: { status: 500, data: { detail: "Boom" } } }),
    );
    await user.click(
      screen.getByRole("button", { name: "Add Manual Attendance" }),
    );
    expect(errorFrom).toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("Check in now approval flow", () => {
  it("returns focus to Check in now after Cancel", async () => {
    const user = userEvent.setup({ delay: null });
    recordMutate.mockImplementation((_b, o) => o.onError(reviewError));
    render(<CheckInButton sevadarId="sevadar-1" />);
    await user.click(screen.getByRole("button", { name: "Check in now" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Check in now" }),
      ).toHaveFocus(),
    );
  });

  it("opens the dialog on a review-required refusal", async () => {
    const user = userEvent.setup({ delay: null });
    recordMutate.mockImplementation((_b, o) => o.onError(reviewError));
    render(<CheckInButton sevadarId="sevadar-1" />);
    await user.click(screen.getByRole("button", { name: "Check in now" }));
    expect(
      screen.getByRole("dialog", { name: "Approval needed" }),
    ).toBeVisible();
    await user.type(
      screen.getByLabelText("Reason for the approver"),
      "Forgot to log it",
    );
    reviewMutate.mockImplementation((_b, o) => o.onSuccess());
    await user.click(screen.getByRole("button", { name: "Send for approval" }));
    expect(reviewMutate).toHaveBeenCalledWith(
      { reason: "Forgot to log it" },
      expect.anything(),
    );
  });
});
