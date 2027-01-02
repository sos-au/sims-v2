import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  AttendanceRecord,
  QrCheckInPreviewResponse,
} from "@/lib/api-types";
import { setDisplayTimeZone } from "@/lib/utils";
import { KIOSK_RETURN_MS, QrCheckIn } from "./qr-check-in";

const previewMutate = vi.fn();
const checkInMutate = vi.fn();
const checkOutMutate = vi.fn();

let previewHook = {
  mutate: previewMutate,
  mutateAsync: previewMutate,
  isPending: false,
};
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
      card_id: "37103",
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
  back_dated: false,
  modified: false,
};

function resolveWith(preview: QrCheckInPreviewResponse) {
  previewMutate.mockImplementationOnce((_body, options) => {
    options?.onSuccess(preview);
    return Promise.resolve(preview);
  });
}

async function waitForPreviewResolution() {
  await waitFor(() => expect(previewMutate).toHaveBeenCalledOnce());
}

// The alert sets its instruction in bold, so match the paragraph's whole text.
function paragraphsWithText(text: string) {
  return screen.queryAllByText(
    (_content, element) =>
      element?.tagName === "P" && element.textContent === text,
  );
}

// The alert reads out its own content, so it carries no separate name.
function alertWithHeading(name: string) {
  const alert = screen.getByRole("alert");
  expect(within(alert).getByRole("heading", { name })).toBeVisible();
  expect(alert).not.toHaveAttribute("aria-labelledby");
  return alert;
}

beforeEach(() => setDisplayTimeZone("Australia/Melbourne"));

afterEach(() => {
  cleanup();
  setDisplayTimeZone(null);
  previewMutate.mockReset();
  checkInMutate.mockReset();
  checkOutMutate.mockReset();
  previewHook = {
    mutate: previewMutate,
    mutateAsync: previewMutate,
    isPending: false,
  };
  checkInHook = { mutate: checkInMutate, isPending: false };
  checkOutHook = { mutate: checkOutMutate, isPending: false };
});

describe("QrCheckIn", () => {
  it("shows the scan empty state without manual controls", () => {
    render(<QrCheckIn />);

    expect(
      screen.getByRole("heading", { name: "Ready to scan" }),
    ).toBeVisible();
    expect(
      screen.getByText("Scan a sevadar card with your phone camera."),
    ).toBeVisible();
    expect(screen.queryByLabelText(/Manual fallback/)).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Review check-in" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to SIMS" })).toHaveAttribute(
      "href",
      "/",
    );
  });

  it("scrubs a deep-link token from the address bar after bootstrap", async () => {
    const replaceState = vi.spyOn(window.history, "replaceState");
    resolveWith(previewFor());

    render(<QrCheckIn initialToken="opaque-token" />);

    await waitFor(() => expect(previewMutate).toHaveBeenCalledOnce());
    expect(previewMutate).toHaveBeenCalledWith({ token: "opaque-token" });
    expect(replaceState).toHaveBeenCalledWith(null, "", "/check-in");
    expect(
      screen.getByRole("heading", { name: "Attendance check in" }),
    ).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("Attendance check in");
    expect(screen.getAllByRole("heading")).toHaveLength(1);
    expect(
      screen.queryByRole("link", { name: "Back to SIMS" }),
    ).not.toBeInTheDocument();
  });
  it("scrubs unsupported query values before showing the empty state", () => {
    window.history.pushState({}, "", "/check-in?token=%3Cunsupported%3E");

    render(<QrCheckIn />);

    expect(window.location.pathname).toBe("/check-in");
    expect(window.location.search).toBe("");
    expect(
      screen.getByRole("heading", { name: "Ready to scan" }),
    ).toBeVisible();
    expect(previewMutate).not.toHaveBeenCalled();

    window.history.replaceState(null, "", "/");
  });
  it("keeps long preview values wrapped inside the mobile route", async () => {
    const longName = "A".repeat(180);
    const poolSeva = "Pool seva ".repeat(30);
    resolveWith(
      previewFor({
        person: {
          ...previewFor().person,
          display_name: longName,
        },
        pool_seva: poolSeva,
        gates: [
          {
            code: "CERTIFICATE",
            label: "Gate ".repeat(30),
            status: "BLOCKED",
            detail: "Detail ".repeat(30),
            blocks_check_in: true,
          },
        ],
      }),
    );

    render(<QrCheckIn initialToken="opaque-token" />);

    await waitFor(() => {
      expect(screen.getByText(longName)).toBeVisible();
    });
    expect(screen.getByRole("region", { name: "QR check-in" })).toHaveStyle(
      "overflow-wrap: anywhere",
    );
    expect(screen.getByText(/Pool seva:/)).toHaveTextContent(poolSeva.trim());
  });

  it("renders the complete photo inside the portrait frame", async () => {
    resolveWith(
      previewFor({
        person: {
          ...previewFor().person,
          photo_url: "/api/v1/files/file-1?variant=profile",
        },
      }),
    );

    render(<QrCheckIn initialToken="opaque-token" />);

    await waitForPreviewResolution();
    const photo = await screen.findByRole("img", { name: "Sevadar photo" });
    expect(photo).toHaveClass("qr-check-in-person-photo-image");
    expect(photo).toHaveAttribute(
      "src",
      "/api/v1/files/file-1?variant=profile",
    );
    expect(photo.parentElement).toHaveClass("qr-check-in-person-photo-window");
    expect(photo.parentElement?.parentElement).toHaveClass(
      "qr-check-in-person-photo",
    );
  });

  it("keeps the portrait frame when the photo is unavailable", async () => {
    resolveWith(previewFor());

    render(<QrCheckIn initialToken="opaque-token" />);

    await waitForPreviewResolution();
    expect(screen.getByRole("img", { name: "Sevadar photo" })).toHaveClass(
      "qr-check-in-person-photo",
    );
  });

  it("shows the check-in time in the database centre zone", async () => {
    resolveWith(
      previewFor({
        attendance_status: "CHECKED_IN",
        attendance_started_at: "2026-09-10T03:00:00Z",
        centre_timezone: "Australia/Perth",
      }),
    );

    render(<QrCheckIn initialToken="opaque-token" />);

    await waitForPreviewResolution();
    expect(screen.getByText(/Checked in at 01:00 pm/)).toBeVisible();
  });

  it("posts checkout for an open attendance session and shows the result", async () => {
    const user = userEvent.setup({ delay: null });
    resolveWith(
      previewFor({
        attendance_status: "CHECKED_IN",
        attendance_started_at: "2026-09-10T03:00:00Z",
        pool_seva: "Kitchen",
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
    expect(screen.queryByText(/Australia\/Melbourne/)).not.toBeInTheDocument();
    expect(screen.getByText("Pool seva:")).toBeVisible();
    expect(screen.getByText("Kitchen")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Check out" }));

    expect(checkOutMutate).toHaveBeenCalledWith(
      { token: "opaque-token", centre_id: "centre-1" },
      expect.anything(),
    );
    expect(screen.getByText("Attendance recorded")).toBeVisible();
    expect(screen.getByText(/checked out/i)).toBeVisible();
    expect(screen.getByRole("link", { name: "Back to SIMS" })).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Scan next" }),
    ).not.toBeInTheDocument();
  });

  it("keeps cancellation terminal without a scan-next action", async () => {
    const user = userEvent.setup({ delay: null });
    resolveWith(previewFor());

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(
      screen.getByRole("heading", { name: "Attendance not recorded" }),
    ).toBeVisible();
    expect(screen.getByText("Check in cancelled")).toBeVisible();
    expect(checkInMutate).not.toHaveBeenCalled();
    expect(checkOutMutate).not.toHaveBeenCalled();
    expect(
      screen.queryByRole("button", { name: "Scan next" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to SIMS" })).toBeVisible();
  });

  it("adds the generic office line only when the server sent no message", async () => {
    const user = userEvent.setup({ delay: null });
    resolveWith(previewFor());
    checkInMutate.mockImplementationOnce((_body, options) => {
      options.onError(new Error("network"));
    });

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();
    await user.click(screen.getByRole("button", { name: "Check in" }));

    expect(screen.getByText("Please check with office")).toBeVisible();
  });

  it("maps a check-in 404 to the not-found terminal state", async () => {
    const user = userEvent.setup({ delay: null });
    resolveWith(previewFor());
    checkInMutate.mockImplementationOnce((_body, options) => {
      options.onError({
        isAxiosError: true,
        response: {
          status: 404,
          data: {
            detail:
              "Check in cannot be completed because SIMS does not recognise this QR code. Ask the sevadar for their current card, or find the sevadar by name, then try again.",
          },
        },
      });
    });

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();
    await user.click(screen.getByRole("button", { name: "Check in" }));

    expect(
      screen.getByRole("heading", { name: "Attendance not recorded" }),
    ).toBeVisible();
    expect(
      screen.getByText(
        "Check in cannot be completed because SIMS does not recognise this QR code. Ask the sevadar for their current card, or find the sevadar by name, then try again.",
      ),
    ).toBeVisible();
    expect(screen.queryByText("Please check with office")).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Scan next" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to SIMS" })).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Retry" }),
    ).not.toBeInTheDocument();
  });

  it("shows the server text for a 410 on check-in and offers no retry", async () => {
    const user = userEvent.setup({ delay: null });
    const detail =
      "Check-in cannot be completed because this QR code was replaced. Ask the sevadar to use the new card, or see the office.";
    resolveWith(previewFor());
    checkInMutate.mockImplementationOnce((_body, options) => {
      options.onError({
        isAxiosError: true,
        response: { status: 410, data: { detail } },
      });
    });

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();
    await user.click(screen.getByRole("button", { name: "Check in" }));

    expect(screen.getByText(detail)).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Retry" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to SIMS" })).toBeVisible();
  });

  it("shows the blocked active seva sentence once with no second instruction", async () => {
    const sentence =
      "Check-in not recorded. Akashdeep Singh has no active seva at this centre. Please see the admin office.";
    resolveWith(
      previewFor({
        can_check_in: false,
        gates: [
          {
            code: "ACTIVE_SEVA",
            label: "Active seva",
            status: "BLOCKED",
            detail: sentence,
            blocks_check_in: true,
          },
        ],
      }),
    );

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();

    const alert = alertWithHeading("Attendance not recorded");
    const paragraphs = paragraphsWithText(sentence);
    expect(paragraphs).toHaveLength(1);
    expect(alert).toContainElement(paragraphs[0]);
    expect(screen.getAllByText(/Please see the admin office/)).toHaveLength(1);
    expect(
      screen.queryByText(/Please check with office/),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Check in" }),
    ).not.toBeInTheDocument();
  });

  it("lists every blocking rule once in one alert with one instruction", async () => {
    resolveWith(
      previewFor({
        can_check_in: false,
        gates: [
          {
            code: "ACTIVE_SEVA",
            label: "Active seva",
            status: "BLOCKED",
            detail:
              "Check-in not recorded. Akashdeep Singh has no active seva at this centre. Please see the admin office.",
            blocks_check_in: true,
          },
          {
            code: "CERTIFICATE:white-card",
            label: "White Card",
            status: "BLOCKED",
            detail:
              "Required certificate is missing. Please see the admin office.",
            blocks_check_in: true,
          },
          {
            code: "TOUR_ASSIGNMENT",
            label: "Tour assignment",
            status: "BLOCKED",
            detail: "No active Tour assignment for Spring Tour",
            blocks_check_in: true,
          },
          {
            code: "CERTIFICATE:first-aid",
            label: "First Aid",
            status: "PASS",
            detail: "Valid certificate recorded",
            blocks_check_in: false,
          },
        ],
      }),
    );

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();

    expect(screen.getAllByRole("alert")).toHaveLength(1);
    const alert = alertWithHeading("Attendance not recorded");
    for (const reason of [
      "Check-in not recorded. Akashdeep Singh has no active seva at this centre.",
      "White Card: Required certificate is missing.",
      "Tour assignment: No active Tour assignment for Spring Tour.",
    ]) {
      expect(screen.getAllByText(reason)).toHaveLength(1);
      expect(alert).toContainElement(screen.getByText(reason));
    }
    expect(screen.getAllByText(/Please see the admin office/)).toHaveLength(1);
    expect(screen.queryByText(/check with office/)).not.toBeInTheDocument();
    expect(screen.getByText("Valid certificate recorded")).toBeVisible();
  });

  it("shows an inactive sevadar's refusal in the alert with one instruction", async () => {
    resolveWith(
      previewFor({
        person_status: "Inactive",
        can_check_in: false,
        gates: [
          {
            code: "ACTIVE_SEVA",
            label: "Active seva",
            status: "BLOCKED",
            detail:
              "Check-in not recorded. Akashdeep Singh has no active seva at this centre. Please see the admin office.",
            blocks_check_in: true,
          },
        ],
      }),
    );

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();

    const alert = alertWithHeading("Attendance not recorded");
    expect(alert).toHaveTextContent("Sevadar not Active!");
    expect(alert).toHaveTextContent(
      "Check-in not recorded. Akashdeep Singh has no active seva at this centre.",
    );
    expect(screen.getAllByText(/Please see the admin office/)).toHaveLength(1);
    expect(screen.queryByText(/check with office/)).not.toBeInTheDocument();
  });

  it("centres the entry-not-allowed alert only", async () => {
    resolveWith(previewFor({ person_status: "Blocked" }));

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();

    expect(alertWithHeading("ENTRY NOT ALLOWED")).toHaveClass("is-centred");
  });

  it("keeps the attendance-not-recorded alert start-aligned", async () => {
    resolveWith(previewFor({ person_status: "Inactive", can_check_in: false }));

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();

    expect(alertWithHeading("Attendance not recorded")).not.toHaveClass(
      "is-centred",
    );
  });

  it("keeps the alert away from allowed check-ins", async () => {
    resolveWith(previewFor());

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Check in" })).toBeEnabled();
  });

  it("does not say check-in was refused when the sevadar is already in", async () => {
    resolveWith(
      previewFor({
        attendance_status: "CHECKED_IN",
        can_check_in: false,
        gates: [
          {
            code: "ACTIVE_SEVA",
            label: "Active seva",
            status: "BLOCKED",
            detail:
              "Check-in not recorded. Akashdeep Singh has no active seva at this centre. Please see the admin office.",
            blocks_check_in: true,
          },
        ],
      }),
    );

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();

    expect(screen.queryByText(/Check-in not recorded/)).not.toBeInTheDocument();
    expect(
      screen.queryByText(/Please check with office/),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Check out" })).toBeEnabled();
  });

  it("shows the no active seva sentence in full and offers no retry", async () => {
    const user = userEvent.setup({ delay: null });
    const message =
      "Check-in not recorded. Asha Test has no active seva at this centre. Please see the admin office.";
    resolveWith(previewFor());
    checkInMutate.mockImplementationOnce((_body, options) => {
      options.onError({
        isAxiosError: true,
        response: {
          status: 409,
          data: { detail: { code: "NO_ACTIVE_SEVA", message } },
        },
      });
    });

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();
    await user.click(screen.getByRole("button", { name: "Check in" }));

    const paragraphs = paragraphsWithText(message);
    expect(paragraphs).toHaveLength(1);
    expect(paragraphs[0]).toBeVisible();
    expect(alertWithHeading("Attendance not recorded")).toContainElement(
      paragraphs[0],
    );
    expect(
      screen.queryByRole("button", { name: "Retry" }),
    ).not.toBeInTheDocument();
  });

  it("shows the server text for a 410 on the preview and offers no retry", async () => {
    const detail =
      "Check-in cannot be completed because this QR code was turned off. See the office.";
    previewMutate.mockRejectedValueOnce({
      isAxiosError: true,
      response: { status: 410, data: { detail } },
    });

    render(<QrCheckIn initialToken="opaque-token" />);

    expect(await screen.findByText(detail)).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Retry" }),
    ).not.toBeInTheDocument();
  });

  it("maps a checkout 404 to the not-found terminal state", async () => {
    const user = userEvent.setup({ delay: null });
    resolveWith(previewFor({ attendance_status: "CHECKED_IN" }));
    checkOutMutate.mockImplementationOnce((_body, options) => {
      options.onError({
        isAxiosError: true,
        response: {
          status: 404,
          data: {
            detail:
              "Check out cannot be completed because SIMS does not recognise this QR code. Ask the sevadar for their current card, or find the sevadar by name, then try again.",
          },
        },
      });
    });

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();
    await user.click(screen.getByRole("button", { name: "Check out" }));

    expect(
      screen.getByRole("heading", { name: "Attendance not recorded" }),
    ).toBeVisible();
    expect(
      screen.getByText(
        "Check out cannot be completed because SIMS does not recognise this QR code. Ask the sevadar for their current card, or find the sevadar by name, then try again.",
      ),
    ).toBeVisible();
    expect(screen.queryByText("Please check with office")).toBeNull();
    expect(screen.getByRole("link", { name: "Back to SIMS" })).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Retry" }),
    ).not.toBeInTheDocument();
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

    expect(screen.getByRole("button", { name: "Check out" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeEnabled();
    expect(screen.getAllByText("White Card")).not.toHaveLength(0);
    expect(screen.getByText("White Card not found!")).toBeVisible();
    expect(
      screen.queryByRole("link", { name: "Back to SIMS" }),
    ).not.toBeInTheDocument();
  });

  it("shows a quiet SIMS link on a refusal without confirmation actions", async () => {
    resolveWith(previewFor({ person_status: "Blocked" }));

    render(<QrCheckIn initialToken="opaque-token" />);
    await waitForPreviewResolution();

    expect(
      screen.getByRole("heading", { name: "ENTRY NOT ALLOWED" }),
    ).toBeVisible();
    const alert = alertWithHeading("ENTRY NOT ALLOWED");
    expect(alert).toHaveTextContent("DO NOT ENTER");
    expect(alert).toHaveTextContent("Please Turn Back");
    expect(
      screen.queryByRole("button", { name: "Check in" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to SIMS" })).toBeVisible();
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
});

describe("QrCheckIn on a kiosk", () => {
  const unauthorised = {
    isAxiosError: true,
    response: { status: 401, data: { detail: "Not authenticated" } },
  };

  // Fake timers stop waitFor from polling, so promises are flushed by hand.
  async function flush() {
    await act(async () => {
      await Promise.resolve();
    });
  }

  async function renderKiosk(onReturn: () => void, token = "opaque-token") {
    const view = render(
      <QrCheckIn initialToken={token} onKioskReturn={onReturn} />,
    );
    await flush();
    return view;
  }

  function expectNoNavigation() {
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Retry" }),
    ).not.toBeInTheDocument();
  }

  function expectReturnAfterFiveSeconds(onReturn: () => void) {
    act(() => vi.advanceTimersByTime(KIOSK_RETURN_MS - 1));
    expect(onReturn).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(1));
    expect(onReturn).toHaveBeenCalledOnce();
  }

  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    window.history.replaceState(null, "", "/");
  });

  it("keeps the check-in screen unchanged", async () => {
    const onReturn = vi.fn();
    resolveWith(previewFor());

    await renderKiosk(onReturn);

    expect(screen.getByRole("button", { name: "Check in" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeVisible();
    act(() => vi.advanceTimersByTime(KIOSK_RETURN_MS * 2));
    expect(onReturn).not.toHaveBeenCalled();
  });

  it("replaces the address with the kiosk check-in path", async () => {
    resolveWith(previewFor());

    await renderKiosk(vi.fn());

    expect(window.location.pathname).toBe("/kiosk/check-in");
    expect(window.location.search).toBe("");
  });

  it("returns to the welcome screen 5 seconds after a recorded check-in", async () => {
    const onReturn = vi.fn();
    resolveWith(previewFor());
    checkInMutate.mockImplementationOnce((_body, options) => {
      options.onSuccess(attendanceRecord);
    });

    await renderKiosk(onReturn);
    fireEvent.click(screen.getByRole("button", { name: "Check in" }));

    expect(screen.getByText("Attendance recorded")).toBeVisible();
    expectNoNavigation();
    expectReturnAfterFiveSeconds(onReturn);
  });

  it("shows no link after a cancelled check-in and returns after 5 seconds", async () => {
    const onReturn = vi.fn();
    resolveWith(previewFor());

    await renderKiosk(onReturn);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.getByText("Check in cancelled")).toBeVisible();
    expectNoNavigation();
    expectReturnAfterFiveSeconds(onReturn);
  });

  it("shows no Retry after a check-in fault and returns after 5 seconds", async () => {
    const onReturn = vi.fn();
    resolveWith(previewFor());
    checkInMutate.mockImplementationOnce((_body, options) => {
      options.onError(new Error("network"));
    });

    await renderKiosk(onReturn);
    fireEvent.click(screen.getByRole("button", { name: "Check in" }));

    expect(
      screen.getByRole("heading", { name: "Attendance Error" }),
    ).toBeVisible();
    expect(screen.getByText("Please check with office")).toBeVisible();
    expectNoNavigation();
    expectReturnAfterFiveSeconds(onReturn);
  });

  it("returns 5 seconds after a refusal at scan", async () => {
    const onReturn = vi.fn();
    resolveWith(previewFor({ person_status: "Inactive", can_check_in: false }));

    await renderKiosk(onReturn);

    alertWithHeading("Attendance not recorded");
    expect(
      screen.queryByRole("button", { name: "Check in" }),
    ).not.toBeInTheDocument();
    expectNoNavigation();
    expectReturnAfterFiveSeconds(onReturn);
  });

  it("shows the signed-out message for a 401 on the preview", async () => {
    const onReturn = vi.fn();
    previewMutate.mockImplementationOnce(() => Promise.reject(unauthorised));

    await renderKiosk(onReturn);

    const alert = alertWithHeading("Attendance not recorded");
    expect(
      paragraphsWithText(
        "This kiosk is not signed in to SIMS. Please see the admin office.",
      ),
    ).toHaveLength(1);
    expect(alert).not.toHaveTextContent("Not authenticated");
    expectNoNavigation();
    expectReturnAfterFiveSeconds(onReturn);
  });

  it("shows the signed-out message for a 401 on check-in", async () => {
    const onReturn = vi.fn();
    resolveWith(previewFor());
    checkInMutate.mockImplementationOnce((_body, options) => {
      options.onError(unauthorised);
    });

    await renderKiosk(onReturn);
    fireEvent.click(screen.getByRole("button", { name: "Check in" }));

    alertWithHeading("Attendance not recorded");
    expect(
      paragraphsWithText(
        "This kiosk is not signed in to SIMS. Please see the admin office.",
      ),
    ).toHaveLength(1);
    expectNoNavigation();
    expectReturnAfterFiveSeconds(onReturn);
  });

  it("goes straight back when no card is in the address", async () => {
    const onReturn = vi.fn();

    render(<QrCheckIn onKioskReturn={onReturn} />);
    await flush();

    expect(onReturn).toHaveBeenCalledOnce();
    expect(screen.queryByText(/phone camera/)).not.toBeInTheDocument();
    expectNoNavigation();
  });

  it("does not return after the result has left the screen", async () => {
    const onReturn = vi.fn();
    resolveWith(previewFor());
    checkInMutate.mockImplementationOnce((_body, options) => {
      options.onSuccess(attendanceRecord);
    });

    const view = await renderKiosk(onReturn);
    fireEvent.click(screen.getByRole("button", { name: "Check in" }));
    act(() => vi.advanceTimersByTime(2000));
    view.unmount();
    act(() => vi.advanceTimersByTime(KIOSK_RETURN_MS));

    expect(onReturn).not.toHaveBeenCalled();
  });
});
