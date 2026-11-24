import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Sevadar } from "@/lib/api-types";
import { toast } from "sonner";
import { setDisplayTimeZone } from "@/lib/utils";
import { ManualAttendance } from "./manual-attendance";

const recordMutate = vi.fn();
let recordHook = { mutate: recordMutate, isPending: false };
let sevadarsHook: {
  data: { items: Sevadar[] };
  isFetching: boolean;
} = { data: { items: [] }, isFetching: false };

vi.mock("@/lib/attendance-api", () => ({
  useRecordAttendance: () => recordHook,
}));

vi.mock("@/lib/attendance-review-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/attendance-review-api")>()),
  useSubmitReviewEntry: () => ({ mutate: vi.fn(), isPending: false }),
}));

vi.mock("@/lib/people-api", () => ({
  useSevadars: () => sevadarsHook,
}));

const sevadar: Sevadar = {
  id: "sevadar-1",
  sangat_id: "sangat-1",
  centre_id: "centre-1",
  first_name: "Asha",
  last_name: "Singh",
  gender: "FEMALE",
  mobile: "0400111222",
  email: "asha@example.invalid",
  status: "Active",
  current_seva: {
    category: "Kitchen",
    area: "Cooking",
    sub_area: null,
  },
  human_ref: "S-1",
  sangat_human_ref: "G-1",
  photo_url: null,
  role: null,
  seva_continuous_start_date: null,
  card_id: null,
  simsv1_sevadar_id: null,
};

beforeEach(() => setDisplayTimeZone("Australia/Melbourne"));

afterEach(() => {
  setDisplayTimeZone(null);
  cleanup();
  recordMutate.mockReset();
  recordHook = { mutate: recordMutate, isPending: false };
  sevadarsHook = { data: { items: [] }, isFetching: false };
});

describe("ManualAttendance", () => {
  it("shows the selected sevadar and posts explicit check-in and check-out times", async () => {
    const user = userEvent.setup({ delay: null });
    sevadarsHook = { data: { items: [sevadar] }, isFetching: false };
    recordMutate.mockImplementation((_body, options) => options.onSuccess());

    render(<ManualAttendance centreId="centre-1" />);

    await user.type(
      screen.getByRole("textbox", { name: "Search sevadar" }),
      "Asha",
    );
    expect(screen.getByText("asha@example.invalid")).toBeVisible();
    expect(screen.getByText("Kitchen → Cooking")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Select" }));

    fireEvent.change(screen.getByLabelText("Check-in date"), {
      target: { value: "2000-01-01" },
    });
    fireEvent.change(screen.getByLabelText("Check-in time"), {
      target: { value: "09:00" },
    });
    fireEvent.change(screen.getByLabelText("Check-out date"), {
      target: { value: "2000-01-01" },
    });
    fireEvent.change(screen.getByLabelText("Check-out time"), {
      target: { value: "17:00" },
    });
    await user.click(
      screen.getByRole("button", { name: "Add Manual Attendance" }),
    );

    expect(recordMutate).toHaveBeenCalledWith(
      {
        start_time: "2000-01-01T09:00:00",
        end_time: "2000-01-01T17:00:00",
      },
      expect.anything(),
    );
    expect(screen.getByRole("textbox", { name: "Search sevadar" })).toHaveValue(
      "",
    );
  });

  it("shows the no active seva sentence in full and records nothing", async () => {
    const user = userEvent.setup({ delay: null });
    const message =
      "Check-in not recorded. Asha Singh has no active seva at this centre. Please see the admin office.";
    sevadarsHook = { data: { items: [sevadar] }, isFetching: false };
    recordMutate.mockImplementation((_body, options) =>
      options.onError({
        isAxiosError: true,
        response: {
          status: 409,
          data: { detail: { code: "NO_ACTIVE_SEVA", message } },
        },
      }),
    );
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
    await user.click(
      screen.getByRole("button", { name: "Add Manual Attendance" }),
    );

    expect(screen.getByRole("alert")).toHaveTextContent(message);
  });

  it("offers no Refresh action on the no active seva toast", async () => {
    const user = userEvent.setup({ delay: null });
    const toastError = vi.spyOn(toast, "error").mockReturnValue("t");
    const message =
      "Check-in not recorded. Asha Singh has no active seva at this centre. Please see the admin office.";
    sevadarsHook = { data: { items: [sevadar] }, isFetching: false };
    recordMutate.mockImplementation((_body, options) =>
      options.onError({
        isAxiosError: true,
        response: {
          status: 409,
          data: { detail: { code: "NO_ACTIVE_SEVA", message } },
        },
      }),
    );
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
    await user.click(
      screen.getByRole("button", { name: "Add Manual Attendance" }),
    );

    expect(toastError).toHaveBeenCalledTimes(1);
    expect(toastError.mock.calls[0][1]).toMatchObject({
      description: message,
      action: undefined,
    });
    toastError.mockRestore();
  });

  it("explains the missing sevadar before attempting a write", async () => {
    const user = userEvent.setup({ delay: null });
    render(<ManualAttendance centreId="centre-1" />);

    await user.click(
      screen.getByRole("button", { name: "Add Manual Attendance" }),
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Choose a sevadar first.",
    );
    expect(recordMutate).not.toHaveBeenCalled();
  });
});
