"use client";

/**
 * Bulk-assign seva — pick one Event + seva area (Category -> Area -> Sub-area
 * leaf) + role, then select many sevadars and create the same ACTIVE
 * assignment for each (legacy Seva page bulk workflow). One atomic API
 * request: either every selected sevadar is assigned or none is. Sevadars
 * ticked on the Seva Assignments page arrive pre-selected here.
 */
import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import * as React from "react";
import { useQueryClient } from "@tanstack/react-query";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { Avatar, Field, fullName, inputStyle } from "@/components/primitives";
import { fileUrl } from "@/lib/api";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { useCentre } from "@/components/centre-context";
import { useSevaAreaFullTree } from "@/lib/areas-api";
import { useEvents } from "@/lib/events-api";
import { useSevadars } from "@/lib/people-api";
import {
  bulkAssignSeva,
  SEVA_ASSIGNMENTS_KEY,
} from "@/lib/seva-assignments-api";
import { getApiErrorDetail } from "@/lib/api-error";
import type { SevaAreaNode, SevaRole } from "@/lib/api-types";
import { getTodayIsoDate } from "@/lib/utils";

const EXCLUDED_NAMES = new Set(["Attendance Register"]);
const MAX_BULK = 200;

const ROLE_OPTIONS: { value: SevaRole; label: string }[] = [
  { value: "SEVADAR", label: "Sevadar" },
  { value: "HEAD_SEVADAR", label: "Head Sevadar" },
  { value: "SECOND_INCHARGE", label: "Second Incharge" },
  { value: "RELIEF_SEVADAR", label: "Relief Sevadar" },
  { value: "ASSISTANT_SECRETARY", label: "Assistant Secretary" },
  { value: "TREASURER", label: "Treasurer" },
  { value: "CONVENOR", label: "Convenor" },
  { value: "SECRETARY", label: "Secretary" },
  { value: "NATIONAL_TREASURER", label: "National Treasurer" },
  { value: "CHAIRMAN", label: "Chairman" },
  { value: "REPRESENTATIVE", label: "Representative" },
  { value: "THIRD_INCHARGE", label: "Third Incharge" },
  { value: "SECONDARY", label: "Secondary" },
  { value: "SECONDARY_BEFORE", label: "Secondary (Before)" },
  { value: "SECONDARY_AFTER", label: "Secondary (After)" },
];

export type BulkAssignInitialSevadar = { id: string; label: string };

export function BulkAssignDialog({
  open,
  onOpenChange,
  initialSevadars = [],
  onAssigned,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  /** Sevadars already ticked on the calling page; pre-selected on open. */
  initialSevadars?: BulkAssignInitialSevadar[];
  /** Called once after a successful (atomic) assignment. */
  onAssigned?: () => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <BulkAssignBody
          onOpenChange={onOpenChange}
          initialSevadars={initialSevadars}
          onAssigned={onAssigned}
        />
      )}
    </Dialog>
  );
}

function BulkAssignBody({
  onOpenChange,
  initialSevadars,
  onAssigned,
}: {
  onOpenChange: (v: boolean) => void;
  initialSevadars: BulkAssignInitialSevadar[];
  onAssigned?: () => void;
}) {
  const qc = useQueryClient();
  const { centreId, isAllCentres } = useCentre();
  const { data: tree = [] } = useSevaAreaFullTree(undefined, centreId);
  const { data: events = [] } = useEvents(
    centreId,
    false,
    true,
    0,
    500,
    isAllCentres,
  );
  const today = getTodayIsoDate();

  const [eventId, setEventId] = React.useState("");
  const [categoryId, setCategoryId] = React.useState("");
  const [areaId, setAreaId] = React.useState("");
  const [leafId, setLeafId] = React.useState("");
  const [role, setRole] = React.useState<SevaRole>("SEVADAR");
  const [startDate, setStartDate] = React.useState(today);
  const [comments, setComments] = React.useState("");
  const [pickerSearch, setPickerSearch] = React.useState("");
  const [pickerDebounced, setPickerDebounced] = React.useState("");
  const [selected, setSelected] = React.useState<Map<string, string>>(
    () =>
      new Map(initialSevadars.slice(0, MAX_BULK).map((s) => [s.id, s.label])),
  );
  const [running, setRunning] = React.useState(false);
  const [assignedCount, setAssignedCount] = React.useState<number | null>(null);
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null);

  React.useEffect(() => {
    const t = setTimeout(() => setPickerDebounced(pickerSearch), 300);
    return () => clearTimeout(t);
  }, [pickerSearch]);

  const { data: sevadarPage, isLoading: sevadarsLoading } = useSevadars({
    centreId,
    allCentres: isAllCentres,
    search: pickerDebounced || undefined,
    status: "Active",
    limit: 50,
  });
  const candidates = sevadarPage?.items ?? [];

  const selectedEvent = events.find((ev) => ev.id === eventId) ?? null;
  const eventTypeId = selectedEvent?.event_type_id ?? null;
  const categories = React.useMemo(() => {
    const scoped = eventTypeId
      ? tree.filter((c) => c.event_type_id === eventTypeId)
      : [];
    return scoped.filter((c) => !EXCLUDED_NAMES.has(c.name));
  }, [tree, eventTypeId]);
  const areas: SevaAreaNode[] = React.useMemo(
    () =>
      (categories.find((c) => c.id === categoryId)?.children ?? []).filter(
        (a) => !EXCLUDED_NAMES.has(a.name),
      ),
    [categories, categoryId],
  );
  const subAreas: SevaAreaNode[] = React.useMemo(
    () => areas.find((a) => a.id === areaId)?.children ?? [],
    [areas, areaId],
  );

  const toggle = (id: string, label: string) => {
    setSelected((current) => {
      const next = new Map(current);
      if (next.has(id)) next.delete(id);
      else if (next.size >= MAX_BULK)
        feedback.error(`Select no more than ${MAX_BULK} sevadars at once.`);
      else next.set(id, label);
      return next;
    });
  };

  const canSubmit =
    !!eventId &&
    !!leafId &&
    selected.size > 0 &&
    !running &&
    assignedCount === null;

  const onSubmit = async () => {
    if (!canSubmit) return;
    setRunning(true);
    setErrorMsg(null);
    try {
      const records = await bulkAssignSeva(Array.from(selected.keys()), {
        event_id: eventId,
        seva_area_id: leafId,
        role,
        start_date: startDate || null,
        comments: comments.trim() || null,
      });
      setAssignedCount(records.length);
      onAssigned?.();
      void qc.invalidateQueries({ queryKey: [SEVA_ASSIGNMENTS_KEY] });
      feedback.success(
        `Seva assigned to ${records.length} sevadar${records.length === 1 ? "" : "s"}`,
      );
    } catch (error) {
      const detail = getApiErrorDetail(error);
      let message =
        typeof detail === "string" ? detail : "Bulk assignment failed";
      // Present the offending sevadar by name where the API named them by id.
      for (const [id, label] of selected) message = message.replace(id, label);
      setErrorMsg(`Nothing was assigned. ${message}`);
    } finally {
      setRunning(false);
    }
  };

  return (
    <DialogContent
      showCloseButton={false}
      className="p-0 sm:max-w-[640px] overflow-hidden gap-0"
    >
      <div
        className="card-pad"
        style={{ borderBottom: "1px solid var(--line)" }}
      >
        <div className="row" style={{ justifyContent: "space-between" }}>
          <div>
            <h2 className="sec" style={{ fontSize: 17 }}>
              Assign seva in bulk
            </h2>
            <div className="sec-sub" style={{ marginTop: 3 }}>
              One event and seva area, applied to every selected sevadar
            </div>
          </div>
          <button
            className="icon-btn"
            onClick={() => onOpenChange(false)}
            aria-label="Close"
          >
            <Icon name="x" />
          </button>
        </div>
      </div>

      <div
        className="card-pad"
        style={{ maxHeight: "65vh", overflowY: "auto" }}
      >
        {assignedCount !== null ? (
          <div className="col" style={{ gap: 10 }}>
            <p style={{ fontSize: 14, margin: 0 }}>
              Assigned to <strong>{assignedCount}</strong> sevadar
              {assignedCount === 1 ? "" : "s"}.
            </p>
          </div>
        ) : (
          <div className="col" style={{ gap: 14 }}>
            <Field label="Event">
              <select
                style={inputStyle}
                value={eventId}
                onChange={(e) => {
                  setEventId(e.target.value);
                  setCategoryId("");
                  setAreaId("");
                  setLeafId("");
                }}
              >
                <option value="">Select event…</option>
                {events.map((ev) => (
                  <option key={ev.id} value={ev.id}>
                    {ev.name}
                  </option>
                ))}
              </select>
            </Field>

            <div
              style={{
                display: "grid",
                gridTemplateColumns: "1fr 1fr 1fr",
                gap: 12,
              }}
            >
              <Field label="Category">
                <select
                  style={inputStyle}
                  value={categoryId}
                  disabled={!eventTypeId}
                  onChange={(e) => {
                    setCategoryId(e.target.value);
                    setAreaId("");
                    setLeafId("");
                  }}
                >
                  <option value="">
                    {eventTypeId ? "Select…" : "Event first"}
                  </option>
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Area">
                <select
                  style={inputStyle}
                  value={areaId}
                  disabled={!categoryId}
                  onChange={(e) => {
                    setAreaId(e.target.value);
                    setLeafId("");
                  }}
                >
                  <option value="">Select…</option>
                  {areas.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Sub-area">
                <select
                  style={inputStyle}
                  value={leafId}
                  disabled={!areaId}
                  onChange={(e) => setLeafId(e.target.value)}
                >
                  <option value="">Select…</option>
                  {subAreas.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </Field>
            </div>

            <div
              style={{
                display: "grid",
                gridTemplateColumns: "1fr 1fr",
                gap: 12,
              }}
            >
              <Field label="Role">
                <select
                  style={inputStyle}
                  value={role}
                  onChange={(e) => {
                    const next = ROLE_OPTIONS.find(
                      (o) => o.value === e.target.value,
                    )?.value;
                    if (next) setRole(next);
                  }}
                >
                  {ROLE_OPTIONS.map((r) => (
                    <option key={r.value} value={r.value}>
                      {r.label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Start date">
                <input
                  style={inputStyle}
                  type="date"
                  value={startDate}
                  onChange={(e) => setStartDate(e.target.value)}
                />
              </Field>
            </div>

            <Field label="Sevadars">
              <div className="col" style={{ gap: 8 }}>
                <div className="searchbar">
                  <Icon name="search" />
                  <input
                    placeholder="Search active sevadars by name, phone or ID…"
                    value={pickerSearch}
                    onChange={(e) => setPickerSearch(e.target.value)}
                  />
                </div>
                {selected.size > 0 && (
                  <div
                    className="row"
                    style={{ flexWrap: "wrap", gap: 6 }}
                    aria-label="Selected sevadars"
                  >
                    {Array.from(selected, ([id, label]) => (
                      <span
                        key={id}
                        className="row"
                        style={{
                          gap: 6,
                          padding: "3px 6px 3px 10px",
                          border: "1px solid var(--line)",
                          borderRadius: 999,
                          fontSize: 12.5,
                          alignItems: "center",
                        }}
                      >
                        {label}
                        <button
                          type="button"
                          className="icon-btn"
                          style={{ width: 20, height: 20 }}
                          aria-label={`Remove ${label}`}
                          onClick={() => toggle(id, label)}
                        >
                          <Icon name="x" style={{ width: 12, height: 12 }} />
                        </button>
                      </span>
                    ))}
                  </div>
                )}
                <div
                  style={{
                    maxHeight: 220,
                    overflowY: "auto",
                    border: "1px solid var(--line)",
                    borderRadius: 10,
                  }}
                >
                  {candidates.length === 0 ? (
                    <p
                      className="faint"
                      style={{ fontSize: 13, margin: 0, padding: 12 }}
                    >
                      {sevadarsLoading
                        ? "Loading sevadars…"
                        : "No active sevadars match."}
                    </p>
                  ) : (
                    candidates.map((sd) => {
                      const name = fullName(sd.first_name, sd.last_name);
                      const checked = selected.has(sd.id);
                      return (
                        <label
                          key={sd.id}
                          className="row"
                          style={{
                            gap: 10,
                            padding: "8px 12px",
                            borderTop: "1px solid var(--line-soft)",
                            cursor: "pointer",
                            alignItems: "center",
                          }}
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggle(sd.id, name)}
                          />
                          <Avatar
                            name={name}
                            size={26}
                            src={fileUrl(sd.photo_url)}
                          />
                          <span style={{ flex: 1, minWidth: 0 }}>
                            <span style={{ fontSize: 13.5, fontWeight: 600 }}>
                              {name}
                            </span>
                            <span
                              className="faint"
                              style={{ fontSize: 12, marginLeft: 8 }}
                            >
                              {sd.human_ref ?? ""}
                              {sd.mobile ? ` · ${sd.mobile}` : ""}
                            </span>
                          </span>
                        </label>
                      );
                    })
                  )}
                </div>
                <span className="faint" style={{ fontSize: 12 }}>
                  {selected.size} selected (max {MAX_BULK})
                </span>
              </div>
            </Field>

            {errorMsg && (
              <p
                role="alert"
                style={{ color: "var(--danger)", fontSize: 13, margin: 0 }}
              >
                {errorMsg}
              </p>
            )}

            <Field label="Comments">
              <textarea
                style={{ ...inputStyle, minHeight: 60, resize: "vertical" }}
                value={comments}
                maxLength={500}
                placeholder="Optional note applied to every assignment"
                onChange={(e) => setComments(e.target.value)}
              />
            </Field>
          </div>
        )}
      </div>

      <div className="card-pad" style={{ borderTop: "1px solid var(--line)" }}>
        <div className="row" style={{ justifyContent: "flex-end", gap: 10 }}>
          <SimsActionButton
            className="btn btn-ghost"
            onClick={() => onOpenChange(false)}
            disabled={running}
          >
            {assignedCount !== null ? "Close" : "Cancel"}
          </SimsActionButton>
          {assignedCount === null && (
            <SimsActionButton
              className="btn btn-primary"
              onClick={() => void onSubmit()}
              disabled={!canSubmit}
            >
              <Icon name="check" />{" "}
              {running
                ? "Assigning…"
                : `Assign to ${selected.size || ""} sevadar${selected.size === 1 ? "" : "s"}`}
            </SimsActionButton>
          )}
        </div>
      </div>
    </DialogContent>
  );
}
