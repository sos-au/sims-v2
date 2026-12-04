"use client";

import * as React from "react";
import { MinePanel } from "@/components/attendance/review-mine";
import { WaitingPanel } from "@/components/attendance/review-waiting";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

type Tab = "waiting" | "mine";
type TabList = Array<[Tab, string]>;

function NoAccess() {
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

function Tabs({
  tabs,
  tab,
  onPick,
}: {
  tabs: TabList;
  tab: Tab;
  onPick: (tab: Tab) => void;
}) {
  const moveTab = (event: React.KeyboardEvent, index: number) => {
    const step =
      event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    const target =
      event.key === "Home"
        ? 0
        : event.key === "End"
          ? tabs.length - 1
          : (index + step + tabs.length) % tabs.length;
    if (!step && event.key !== "Home" && event.key !== "End") return;
    event.preventDefault();
    onPick(tabs[target][0]);
    document.getElementById(`approvals-tab-${tabs[target][0]}`)?.focus();
  };

  return (
    <div className="tabs" role="tablist" aria-label="Approval lists">
      {tabs.map(([key, label], index) => (
        <button
          key={key}
          type="button"
          role="tab"
          id={`approvals-tab-${key}`}
          aria-selected={tab === key}
          aria-controls="approvals-panel"
          tabIndex={tab === key ? 0 : -1}
          onKeyDown={(event) => moveTab(event, index)}
          className={`tab${tab === key ? " on" : ""}`}
          onClick={() => onPick(key)}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

export default function ApprovalsPage() {
  const { can, isLoading } = useCurrentUser();
  const canApprove = can("attendance.approve");
  const canSend = can("attendance.manual");
  const [picked, setPicked] = React.useState<Tab>("waiting");

  if (isLoading) return null;
  if (!canApprove && !canSend) return <NoAccess />;

  const tab: Tab =
    canApprove && (picked === "waiting" || !canSend) ? "waiting" : "mine";
  const tabs: TabList = [];
  if (canApprove) tabs.push(["waiting", "Waiting"]);
  if (canSend) tabs.push(["mine", "Sent by me"]);

  return (
    <div className="page fade-in">
      <div className="page-head">
        <h1 className="title">Attendance Approvals</h1>
      </div>
      <Tabs tabs={tabs} tab={tab} onPick={setPicked} />
      <div
        id="approvals-panel"
        role="tabpanel"
        aria-labelledby={`approvals-tab-${tab}`}
        className="pt-4"
      >
        {/* The queue covers every centre the person can act on, so the
            centre switcher does not filter it; the waiting count does the same. */}
        {tab === "waiting" ? (
          <WaitingPanel centreId={null} />
        ) : (
          <MinePanel centreId={null} />
        )}
      </div>
    </div>
  );
}
