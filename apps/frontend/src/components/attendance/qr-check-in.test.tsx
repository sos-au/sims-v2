import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type {
  AttendanceRecord,
  QrCheckInPreviewResponse,
} from "@/lib/api-types";
import { QrCheckIn } from "./qr-check-in";

const previewMutate = vi.fn();
const checkInMutate = vi.fn();
const checkOutMutate = vi.fn();

let previewHook = { mutate: previewMutate, isPending: false };
let checkInHook = { mutate: checkInMutate, isPending: false };
let checkOutHook = { mutate: checkOutMutate, isPending: false };

vi.mock("@/lib/attendance-api", () => ({
  usePreviewQrCredential: () => previewHook,
  useQrCheckIn: () => checkInHook,
  useQrCheckOut: () => checkOutHook,
}));

function previewFor(
  overrides: Partial<QrCheckInPreviewResponse> = {},
): QrCheckInPreviewResponse {
  return {
    person: {
      display_name: "Akashdeep Singh",
      human_ref: "S-7103",
      simsv1_card_id: "37103",
      photo_url: null,
    },
    centre_id: "centre-1",
    credential_kind: "OPAQUE",
    credential_expires_at: null,
    attendance_status: "NONE",
    attendance_started_at: null,
    person_status: "Active",
    blocked_reason: null,
    gates: [
      {
        code: "CENTRE_POLICY",
        label: "Centre policy",
        status: "INFO",
        detail: "No additional check-in gates configured",
        blocks_check_in: false,
      },
    ],
    can_check_in: true,
    pool_seva: null,
    centre_timezone: "Australia/Melbourne",
    ...overrides,
  };
}

const attendanceRecord: AttendanceRecord = {
  id: "attendance-1",
  sevadar_id: "sevadar-1",
  recorded_at: "2026-09-10T04:30:00Z",
  source: "QR",
  capture_method: "CARD_SCAN",
  provenance_confidence: "CONFIRMED",
  end_time: "2026-09-10T04:30:00Z",
};

function resolveWith(preview: QrCheckInPreviewResponse) {
  previewMutate.mockImplementationOnce((_body, options) => {
    options.onSuccess(preview);
  });
}
async function waitForPreviewResolution() {
  await waitFor(() => expect(previewMutate).toHaveBeenCalledOnce());
}

afterEach(() => {
  cleanup();
  previewMutate.mockReset();
  checkInMutate.mockReset();
  checkOutMutate.mockReset();
  previewHook = { mutate: previewMutate, isPending: false };
  checkInHook = { mutate: checkInMutate, isPending: false };
  checkOutHook = { mutate: checkOutMutate, isPending: false };
});

describe("QrCheckIn", () => {
  it("resolves a deep-link token once without rewriting the address bar", async () => {
    const replaceState = vi.spyOn(window.history, "replaceState");
    resolveWith(previewFor());

    render(<QrCheckIn initialToken="opaque-token" />);

    await waitFor(() => expect(previewMutate).toHaveBeenCalledOnce());
    expect(previewMutate).toHaveBeenCalledWith(
      { token: "opaque-token" },
      expect.anything(),
    );
    expect(replaceState).not.toHaveBeenCalled();
    expect(
      screen.getByRole("heading", { name: "Attendance check in" }),
    ).toBeVisible();
  });

  it("posts checkout for an open attendance session and shows the result", async () => {
    const user = userEvent.setup();
    resolveWith(
      previewFor({
        attendance_status: "CHECKED_IN",
        attendance_started_at: "2026-09-10T03:00:00Z",
      }),
    );
    checkOutMutate.mockImplementationOnce((_body, options) => {
      options.onSuccess(attendanceRecord);
    });

    render(<QrCheckIn initialToken="opaque-token" />);

    await waitForPreviewResolution();
    expect(
      screen.getByRole("heading", { name: "Attendance check out" }),
    ).toBeVisible();
    expect(screen.getByText(/Checked in at/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Checkout" }));

    expect(checkOutMutate).toHaveBeenCalledWith(
      { token: "opaque-token", centre_id: "centre-1" },
      expect.anything(),
    );
    expect(screen.getByText("Attendance recorded")).toBeVisible();
    expect(screen.getByText(/checked out/)).toBeVisible();
  });

  it("shows the matching cancelled screen without sending a request", async () => {
    const user = userEvent.setup();
    resolveWith(previewFor());

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(
      screen.getByRole("heading", { name: "Attendance not recorded" }),
    ).toBeVisible();
    expect(screen.getByText(/checkin cancelled/)).toBeVisible();
    expect(checkInMutate).not.toHaveBeenCalled();
    expect(checkOutMutate).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Scan next" })).toBeVisible();
  });
  it("maps a check-in 404 to the not-found terminal state", async () => {
    const user = userEvent.setup();
    resolveWith(previewFor());
    checkInMutate.mockImplementationOnce((_body, options) => {
      options.onError({
        isAxiosError: true,
        response: { status: 404, data: { detail: "QR credential not found" } },
      });
    });

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();
    await user.click(screen.getByRole("button", { name: "Checkin" }));

    expect(
      screen.getByRole("heading", { name: "Attendance not recorded" }),
    ).toBeVisible();
    expect(screen.getByText(/Sevadar not found/)).toBeVisible();
    expect(screen.getByText("Please check with office")).toBeVisible();
    expect(screen.getByRole("button", { name: "Scan next" })).toBeVisible();
  });

  it("maps a checkout 404 to the not-found terminal state", async () => {
    const user = userEvent.setup();
    resolveWith(previewFor({ attendance_status: "CHECKED_IN" }));
    checkOutMutate.mockImplementationOnce((_body, options) => {
      options.onError({
        isAxiosError: true,
        response: { status: 404, data: { detail: "QR credential not found" } },
      });
    });

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();
    await user.click(screen.getByRole("button", { name: "Checkout" }));

    expect(
      screen.getByRole("heading", { name: "Attendance not recorded" }),
    ).toBeVisible();
    expect(screen.getByText(/Sevadar not found/)).toBeVisible();
    expect(screen.getByText("Please check with office")).toBeVisible();
  });

  it("keeps checkout available when a gate blocks new check-in", async () => {
    resolveWith(
      previewFor({
        attendance_status: "CHECKED_IN",
        can_check_in: false,
        gates: [
          {
            code: "CERTIFICATE",
            label: "White Card",
            status: "BLOCKED",
            detail: "White Card not found!",
            blocks_check_in: true,
          },
        ],
      }),
    );

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();

    expect(screen.getByRole("button", { name: "Checkout" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeEnabled();
    expect(screen.getAllByText("White Card")).not.toHaveLength(0);
    expect(screen.getByText("White Card not found!")).toBeVisible();
  });

  it("disables cancel while checkout is pending", async () => {
    resolveWith(previewFor({ attendance_status: "CHECKED_IN" }));
    checkOutHook = { mutate: checkOutMutate, isPending: true };

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();

    expect(
      screen.getByRole("button", { name: "Checking out…" }),
    ).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
  });

  it("ignores a stale check-in success after the QR token changes", async () => {
    const user = userEvent.setup();
    let settleCheckIn!: {
      onSuccess: (record: AttendanceRecord) => void;
      onError: (error: unknown) => void;
    };
    resolveWith(previewFor());
    checkInMutate.mockImplementationOnce((_body, options) => {
      settleCheckIn = options;
    });

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();
    await user.click(screen.getByRole("button", { name: "Checkin" }));
    const tokenInput = screen.getByLabelText(
      "Manual fallback: QR token or card URL",
    );
    await user.clear(tokenInput);
    await user.type(tokenInput, "new-token");

    await act(async () => {
      settleCheckIn.onSuccess(attendanceRecord);
    });

    expect(screen.queryByText("Attendance recorded")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Attendance Error" }),
    ).not.toBeInTheDocument();
  });

  it("ignores a stale check-in error after the QR token changes", async () => {
    const user = userEvent.setup();
    let settleCheckIn!: {
      onSuccess: (record: AttendanceRecord) => void;
      onError: (error: unknown) => void;
    };
    resolveWith(previewFor());
    checkInMutate.mockImplementationOnce((_body, options) => {
      settleCheckIn = options;
    });

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();
    await user.click(screen.getByRole("button", { name: "Checkin" }));
    const tokenInput = screen.getByLabelText(
      "Manual fallback: QR token or card URL",
    );
    await user.clear(tokenInput);
    await user.type(tokenInput, "new-token");

    await act(async () => {
      settleCheckIn.onError(new Error("write failed"));
    });

    expect(screen.queryByText("Attendance recorded")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Attendance Error" }),
    ).not.toBeInTheDocument();
  });
});
