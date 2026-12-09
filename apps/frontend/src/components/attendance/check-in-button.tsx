"use client";

import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import * as React from "react";
import { Icon } from "@/components/icon";
import { useApprovalFlow } from "@/components/attendance/approval-needed-dialog";
import {
  useAttendanceToday,
  useCheckoutAttendance,
  useRecordAttendance,
} from "@/lib/attendance-api";
import { feedback } from "@/lib/feedback";

/**
 * Check-in / check-out toggle. Shows "Check out" while a session is open,
 * otherwise "Check in now" — you can check in and out multiple times a day.
 */
export function CheckInButton({ sevadarId }: { sevadarId: string }) {
  const { data: today } = useAttendanceToday(sevadarId);
  const checkIn = useRecordAttendance(sevadarId);
  const approval = useApprovalFlow(sevadarId);
  const buttonRef = React.useRef<HTMLButtonElement>(null);
  const checkout = useCheckoutAttendance(sevadarId);
  const checkedIn = today?.status === "CHECKED_IN";
  const busy = checkIn.isPending || checkout.isPending;

  const act = () => {
    if (checkedIn)
      checkout.mutate(undefined, {
        onSuccess: () => feedback.success("Checked out"),
        onError: (e: unknown) =>
          feedback.errorFrom(e, {
            title: "Could not check out",
            description: "Try again.",
          }),
      });
    else
      checkIn.mutate(
        {},
        {
          onSuccess: () => feedback.success("Checked in"),
          onError: (e: unknown) => {
            if (approval.intercept(e, {}, buttonRef)) return;
            feedback.errorFrom(e, {
              title: "Could not check in",
              description: "Try again.",
            });
          },
        },
      );
  };

  return (
    <>
      <SimsActionButton
        ref={buttonRef}
        className={`btn btn-sm sevadar-check-in ${checkedIn ? "is-checked-in" : ""}`}
        onClick={act}
        disabled={busy}
      >
        <Icon
          name={checkedIn ? "clock" : "check"}
          style={{ width: 15, height: 15 }}
        />{" "}
        {busy ? "Saving…" : checkedIn ? "Check out" : "Check in now"}
      </SimsActionButton>
      {approval.dialog}
    </>
  );
}
