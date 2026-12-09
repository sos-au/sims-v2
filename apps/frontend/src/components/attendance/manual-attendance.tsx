"use client";

/**
 * Record attendance for a past date against any sevadar in the centre.
 *
 * Date and time are separate inputs on purpose. A combined `datetime-local`
 * opens a browser-owned panel that only closes by clicking away from it, and
 * nothing can be rendered inside that panel to confirm the choice. A date input
 * closes as soon as a day is picked, and a time input has no panel at all.
 */

import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { Avatar } from "@/components/primitives";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { fileUrl } from "@/lib/api";
import { useRecordAttendance } from "@/lib/attendance-api";
import { useApprovalFlow } from "@/components/attendance/approval-needed-dialog";
import { useSevadars } from "@/lib/people-api";
import type { Sevadar } from "@/lib/api-types";
import { getTodayIsoDate } from "@/lib/utils";

const SEARCH_LIMIT = 10;

function fullName(item: Sevadar): string {
  return [item.first_name, item.last_name].filter(Boolean).join(" ") || "—";
}

function sevaArea(item: Sevadar): string {
  if (!item.current_seva) return "—";
  return (
    [
      item.current_seva.category,
      item.current_seva.area,
      item.current_seva.sub_area,
    ]
      .filter(Boolean)
      .join(" → ") || "—"
  );
}

/** A rule separating one part of the form from the next. */
function Divider() {
  return (
    <hr
      style={{
        border: 0,
        borderTop: "1px solid var(--line-strong)",
        margin: "14px 0",
      }}
    />
  );
}

function Detail({
  label,
  value,
  strong,
}: {
  label: string;
  value?: string | null;
  strong?: boolean;
}) {
  return (
    <div className="col" style={{ gap: 2, minWidth: 0 }}>
      <span style={{ fontSize: 13, fontWeight: 700, color: "var(--ink-soft)" }}>
        {label}
      </span>
      <span style={{ fontSize: 13, fontWeight: strong ? 700 : 500 }}>
        {value || "—"}
      </span>
    </div>
  );
}

export function ManualAttendance({ centreId }: { centreId: string | null }) {
  const [search, setSearch] = React.useState("");
  const [selected, setSelected] = React.useState<Sevadar | null>(null);
  const [inDate, setInDate] = React.useState("");
  const [inTime, setInTime] = React.useState("");
  const [outDate, setOutDate] = React.useState("");
  const [outTime, setOutTime] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);

  const today = getTodayIsoDate();
  const trimmed = search.trim();
  const { data, isFetching } = useSevadars({
    centreId,
    search: trimmed || undefined,
    limit: SEARCH_LIMIT,
  });
  // The hook is keyed by id, so an empty string simply parks it until a
  // sevadar is chosen.
  const record = useRecordAttendance(selected?.id ?? "");

  const results = trimmed ? (data?.items ?? []) : [];
  const checkIn = inDate && inTime ? `${inDate}T${inTime}` : "";
  const checkOut = outDate && outTime ? `${outDate}T${outTime}` : "";
  const hasPartialOut = Boolean(outDate) !== Boolean(outTime);

  /** The first reason the entry cannot be recorded, or null. */
  const validate = (): string | null => {
    if (!selected) return "Choose a sevadar first.";
    if (!inDate) return "Choose a check-in date.";
    if (!inTime) return "Choose a check-in time.";
    if (inDate > today)
      return `Check-in is after ${today}. Attendance cannot be recorded in the future.`;
    if (hasPartialOut)
      return outDate
        ? "Choose a check-out time, or clear the check-out date."
        : "Choose a check-out date, or clear the check-out time.";
    if (!checkOut) return null;
    if (outDate > today)
      return `Check-out is after ${today}. Attendance cannot be recorded in the future.`;
    if (checkOut === checkIn)
      return "Check-out is the same as check-in. Choose a later check-out.";
    if (checkOut < checkIn)
      return "Check-out is before check-in. Choose a later check-out.";
    return null;
  };

  const change =
    (setter: (value: string) => void) =>
    (event: React.ChangeEvent<HTMLInputElement>) => {
      setter(event.target.value);
      setError(null);
    };

  /** Return the form to its empty state so the next sevadar can be recorded. */
  const reset = () => {
    setSearch("");
    setSelected(null);
    setInDate("");
    setInTime("");
    setOutDate("");
    setOutTime("");
    setError(null);
  };

  const approval = useApprovalFlow(selected?.id ?? "", reset);
  const addRef = React.useRef<HTMLButtonElement>(null);

  const add = () => {
    const reason = validate();
    if (reason) {
      setError(reason);
      feedback.error(reason);
      return;
    }
    const body = {
      start_time: `${checkIn}:00`,
      ...(checkOut ? { end_time: `${checkOut}:00` } : {}),
    };
    record.mutate(body, {
      onSuccess: () => {
        feedback.success(`Attendance added for ${fullName(selected!)}`);
        reset();
      },
      onError: (e: unknown) => {
        if (approval.intercept(e, body, addRef)) return;
        const normalized = feedback.errorFrom(e, {
          title: "Could not add attendance",
          description: "Try again.",
        });
        setError(normalized.description);
      },
    });
  };

  const control: React.CSSProperties = {
    height: 40,
    padding: "0 9px",
    borderRadius: 8,
    border: `1px solid ${error ? "var(--danger)" : "var(--line-strong)"}`,
    background: "var(--surface)",
    fontSize: 14,
    color: "var(--ink)",
  };
  const caption: React.CSSProperties = {
    fontSize: 13,
    fontWeight: 700,
    color: "var(--ink-soft)",
  };

  return (
    <SimsSurface className="card card-pad" style={{ marginBottom: 18 }}>
      <h2 className="sec" style={{ fontSize: 14, marginBottom: 4 }}>
        Add Manual Attendance
      </h2>
      <p className="faint" style={{ fontSize: 13, margin: "0 0 14px" }}>
        Search for a sevadar, then record a past check-in. Check-out is
        optional.
      </p>

      <div className="searchbar" style={{ maxWidth: 360, marginBottom: 12 }}>
        <Icon name="search" />
        <input
          placeholder="Search sevadar by name or phone…"
          aria-label="Search sevadar"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setSelected(null);
            setError(null);
          }}
        />
      </div>

      <Divider />

      {trimmed && !selected && (
        <div style={{ overflowX: "auto", marginBottom: 14 }}>
          <SimsRecordsTable className="table">
            <thead>
              <tr>
                <th style={{ width: 44 }}>Photo</th>
                <th>Name</th>
                <th>Mobile</th>
                <th>Email</th>
                <th>Seva area</th>
                <th style={{ width: 90 }} />
              </tr>
            </thead>
            <tbody>
              {results.map((item) => (
                <tr key={item.id}>
                  <td>
                    <Avatar
                      name={fullName(item)}
                      size={30}
                      square
                      src={fileUrl(item.photo_url)}
                    />
                  </td>
                  <td style={{ fontWeight: 600 }}>{fullName(item)}</td>
                  <td>{item.mobile || "—"}</td>
                  <td>{item.email || "—"}</td>
                  <td>{sevaArea(item)}</td>
                  <td>
                    <SimsActionButton
                      className="btn btn-ghost btn-sm"
                      onClick={() => {
                        setSelected(item);
                        setError(null);
                      }}
                    >
                      Select
                    </SimsActionButton>
                  </td>
                </tr>
              ))}
              {results.length === 0 && (
                <tr>
                  <td colSpan={6} className="faint" style={{ fontSize: 13 }}>
                    {isFetching
                      ? "Searching…"
                      : "No sevadar matches that search."}
                  </td>
                </tr>
              )}
            </tbody>
          </SimsRecordsTable>
        </div>
      )}

      {selected && (
        <div
          style={{
            padding: "12px 14px",
            marginBottom: 14,
            background: "var(--ok-tint)",
            border: "1px solid var(--ok)",
            borderRadius: 10,
          }}
        >
          <div
            className="row"
            style={{ gap: 12, alignItems: "center", flexWrap: "wrap" }}
          >
            <Avatar
              name={fullName(selected)}
              size={40}
              square
              src={fileUrl(selected.photo_url)}
            />
            <Detail label="Name" value={fullName(selected)} strong />
            <Detail label="Mobile" value={selected.mobile} />
            <Detail label="Email" value={selected.email} />
            <Detail label="Seva area" value={sevaArea(selected)} />
            <Detail label="Status" value={selected.status} />
            <div style={{ flex: 1 }} />
            <SimsActionButton className="btn btn-ghost btn-sm" onClick={reset}>
              Change sevadar
            </SimsActionButton>
          </div>
        </div>
      )}

      <Divider />

      <div
        className="row"
        style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}
      >
        <span style={caption}>Check-In Datetime</span>
        <input
          type="date"
          aria-label="Check-in date"
          value={inDate}
          max={today}
          onChange={change(setInDate)}
          style={control}
        />
        <input
          type="time"
          aria-label="Check-in time"
          value={inTime}
          onChange={change(setInTime)}
          style={{ ...control, width: 110 }}
        />
        <span style={caption}>Check-Out Datetime</span>
        <input
          type="date"
          aria-label="Check-out date"
          value={outDate}
          min={inDate || undefined}
          max={today}
          onChange={change(setOutDate)}
          style={control}
        />
        <input
          type="time"
          aria-label="Check-out time"
          value={outTime}
          onChange={change(setOutTime)}
          style={{ ...control, width: 110 }}
        />
        <SimsActionButton
          ref={addRef}
          className="btn btn-ghost btn-sm"
          onClick={add}
          disabled={record.isPending}
          style={{ height: 40 }}
        >
          <Icon name="plus" style={{ width: 14, height: 14 }} />{" "}
          {record.isPending ? "Saving…" : "Add Manual Attendance"}
        </SimsActionButton>
      </div>

      {error && (
        <InlineFeedback
          variant="error"
          title="Attendance could not be recorded"
          description={error}
        />
      )}
      {approval.dialog}
    </SimsSurface>
  );
}

export default ManualAttendance;
