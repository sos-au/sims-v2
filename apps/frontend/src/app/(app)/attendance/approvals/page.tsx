"use client";

import * as React from "react";
import { useCentre } from "@/components/centre-context";
import { MinePanel } from "@/components/attendance/review-mine";
import { WaitingPanel } from "@/components/attendance/review-waiting";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

type Tab = "waiting" | "mine";

export default function ApprovalsPage() {
  const { centreId } = useCentre();
  const { can, isLoading } = useCurrentUser();
  const canApprove = can("attendance.approve");
  const canSend = can("attendance.manual");
  const [picked, setPicked] = React.useState<Tab>("waiting");

  if (isLoading) return null;
  if (!canApprove && !canSend) {
    return (
      <div className="page fade-in">
        <h1 className="title">Attendance Approvals</h1>
        <p className="faint">
          You need permission to add manual attendance or to approve it to see
          this page. Ask a centre admin to give you that access.
        </p>
      </div>
    );
  }

  const tab: Tab =
    canApprove && (picked === "waiting" || !canSend) ? "waiting" : "mine";
  const tabs: Array<[Tab, string]> = [];
  if (canApprove) tabs.push(["waiting", "Waiting"]);
  if (canSend) tabs.push(["mine", "Sent by me"]);

  return (
    <div className="page fade-in">
      <div className="page-head">
        <h1 className="title">Attendance Approvals</h1>
      </div>
      <div className="tabs" role="tablist" aria-label="Approval lists">
        {tabs.map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="tab"
            id={`approvals-tab-${key}`}
            aria-selected={tab === key}
            aria-controls="approvals-panel"
            className={`tab${tab === key ? " on" : ""}`}
            onClick={() => setPicked(key)}
          >
            {label}
          </button>
        ))}
      </div>
      <div
        id="approvals-panel"
        role="tabpanel"
        aria-labelledby={`approvals-tab-${tab}`}
        style={{ paddingTop: 16 }}
      >
        {tab === "waiting" ? (
          <WaitingPanel centreId={centreId} />
        ) : (
          <MinePanel centreId={centreId} />
        )}
      </div>
    </div>
  );
}
