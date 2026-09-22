"use client";

import * as React from "react";
import { feedback } from "@/lib/feedback";
import { ReasonDialog } from "@/components/feedback/reason-dialog";
import { Badge, Field, inputStyle } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { useEventTypes } from "@/lib/areas-api";
import {
  useCreateEvent,
  useCreateEventType,
  useEventTypesAdmin,
  useEvents,
  useUpdateEvent,
  useUpdateEventType,
  type EventRecord,
} from "@/lib/events-api";
import { formatDisplayDate } from "@/lib/utils";
interface EventDraft {
  name: string;
  eventTypeId: string;
  startDate: string;
  endDate: string;
  notes: string;
}

const emptyDraft: EventDraft = {
  name: "",
  eventTypeId: "",
  startDate: "",
  endDate: "",
  notes: "",
};

const PAGE_SIZE = 50;

function draftFromEvent(event: EventRecord): EventDraft {
  return {
    name: event.name,
    eventTypeId: event.event_type_id,
    startDate: event.start_date ?? "",
    endDate: event.end_date ?? "",
    notes: event.notes ?? "",
  };
}

export default function EventsPage() {
  const { centre, centreId } = useCentre();
  const {
    can,
    canInCentre,
    isNational,
    isLoading: meLoading,
  } = useCurrentUser();
  const canManageEventTypes = isNational && can("event_type.manage");
  const eventTypesAdmin = useEventTypesAdmin(canManageEventTypes);
  const updateEventType = useUpdateEventType();
  const createEventType = useCreateEventType();
  const [newEventTypeName, setNewEventTypeName] = React.useState("");
  const { data: eventTypes = [] } = useEventTypes(
    canInCentre("event.read", centreId),
  );
  const [includeInactive, setIncludeInactive] = React.useState(false);
  const [pagination, setPagination] = React.useState<{
    centreId: string | null;
    page: number;
  }>({ centreId: null, page: 0 });
  const [draft, setDraft] = React.useState<EventDraft>(emptyDraft);
  const [editingEventId, setEditingEventId] = React.useState<string | null>(
    null,
  );
  const [editingCentreId, setEditingCentreId] = React.useState<string | null>(
    null,
  );
  const [renameTarget, setRenameTarget] = React.useState<{
    id: string;
    name: string;
  } | null>(null);
  const page = pagination.centreId === centreId ? pagination.page : 0;
  const isEditing = editingEventId !== null && editingCentreId === centreId;
  const formDraft = editingEventId !== null && !isEditing ? emptyDraft : draft;

  const canRead = canInCentre("event.read", centreId);
  const canWrite = canInCentre("event.write", centreId);
  const eventsQuery = useEvents(
    centreId,
    includeInactive,
    canRead,
    page * PAGE_SIZE,
    PAGE_SIZE,
  );
  const createEvent = useCreateEvent(centreId);
  const updateEvent = useUpdateEvent(centreId);
  const events = eventsQuery.data ?? [];

  if (meLoading) return null;

  if (!canRead) {
    return (
      <div
        className="card card-pad"
        style={{ maxWidth: 560, margin: "40px auto" }}
      >
        <h1 className="title">Events</h1>
        <p className="faint" style={{ marginTop: 8 }}>
          You need <code>event.read</code> to view events for this centre.
        </p>
      </div>
    );
  }

  function updateDraft(field: keyof EventDraft, value: string) {
    setDraft((current) => ({
      ...(editingEventId !== null && !isEditing ? emptyDraft : current),
      [field]: value,
    }));
  }

  function resetEditor() {
    setEditingEventId(null);
    setEditingCentreId(null);
    setDraft(emptyDraft);
  }

  function startEditing(event: EventRecord) {
    setEditingEventId(event.id);
    setEditingCentreId(centreId);
    setDraft(draftFromEvent(event));
  }

  async function saveEvent(event: React.FormEvent) {
    event.preventDefault();
    if (!centreId || !formDraft.name.trim() || !formDraft.eventTypeId) {
      feedback.error("Enter event name and type");
      return;
    }
    if (
      formDraft.startDate &&
      formDraft.endDate &&
      formDraft.endDate < formDraft.startDate
    ) {
      feedback.error("End date must not be before start date");
      return;
    }

    const body = {
      event_type_id: formDraft.eventTypeId,
      name: formDraft.name.trim(),
      start_date: formDraft.startDate || null,
      end_date: formDraft.endDate || null,
      notes: formDraft.notes.trim() || null,
    };
    try {
      if (isEditing && editingEventId) {
        await updateEvent.mutateAsync({ eventId: editingEventId, body });
        feedback.success("Event updated");
      } else {
        await createEvent.mutateAsync({ centre_id: centreId, ...body });
        feedback.success("Event created");
      }
      resetEditor();
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: "Could not save event",
        description: "Try again.",
      });
    }
  }

  async function toggleActive(event: EventRecord) {
    try {
      await updateEvent.mutateAsync({
        eventId: event.id,
        body: { is_active: !event.is_active },
      });
      feedback.success(
        event.is_active ? "Event deactivated" : "Event reactivated",
      );
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: "Could not update event",
        description: "Try again.",
      });
    }
  }

  async function saveEventType(event: React.FormEvent) {
    event.preventDefault();
    if (!newEventTypeName.trim()) {
      feedback.error("Enter event type name");
      return;
    }
    try {
      await createEventType.mutateAsync({
        name: newEventTypeName.trim(),
      });
      setNewEventTypeName("");
      feedback.success("Event type created");
    } catch (error: unknown) {
      feedback.errorFrom(error, {
        title: "Could not create event type",
        description: "Try again.",
      });
    }
  }
  async function renameEventType(name: string) {
    if (!renameTarget) return;
    await updateEventType.mutateAsync({
      eventTypeId: renameTarget.id,
      body: { name },
    });
    feedback.success("Event type renamed");
    setRenameTarget(null);
  }

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">Admin</div>
          <h1 className="title">Events</h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            Scheduled events for {centre?.name ?? "the selected centre"}. Active
            events feed attendance and seva planning.
          </p>
        </div>
        <label className="row" style={{ gap: 8, fontSize: 13, paddingTop: 5 }}>
          <input
            type="checkbox"
            checked={includeInactive}
            onChange={(event) => {
              setIncludeInactive(event.target.checked);
              setPagination({ centreId, page: 0 });
              resetEditor();
            }}
          />
          Show inactive
        </label>
      </div>
      {canManageEventTypes && (
        <section className="card card-pad" style={{ marginBottom: 18 }}>
          <div className="sec" style={{ marginBottom: 10 }}>
            Event types
          </div>
          <p className="faint" style={{ fontSize: 12, marginBottom: 10 }}>
            Global event types are editable by National Admin only.
          </p>
          <form
            onSubmit={saveEventType}
            className="row"
            style={{ gap: 8, flexWrap: "wrap", marginBottom: 10 }}
          >
            <input
              aria-label="New event type name"
              placeholder="Name"
              style={{ ...inputStyle, width: 220 }}
              value={newEventTypeName}
              onChange={(event) => setNewEventTypeName(event.target.value)}
            />
            <button
              className="btn btn-primary btn-sm"
              type="submit"
              disabled={createEventType.isPending}
            >
              Create event type
            </button>
          </form>
          {(eventTypesAdmin.data ?? []).map((eventType) => (
            <div
              key={eventType.id}
              className="row"
              style={{ gap: 8, alignItems: "center", marginTop: 6 }}
            >
              <span style={{ flex: 1 }}>{eventType.name}</span>
              {!eventType.is_active && <span className="faint">Inactive</span>}
              <button
                className="btn btn-ghost btn-sm"
                type="button"
                onClick={() => setRenameTarget(eventType)}
              >
                Rename
              </button>
              <button
                className="btn btn-ghost btn-sm"
                type="button"
                onClick={() =>
                  updateEventType.mutate({
                    eventTypeId: eventType.id,
                    body: { is_active: !eventType.is_active },
                  })
                }
              >
                {eventType.is_active ? "Deactivate" : "Reactivate"}
              </button>
            </div>
          ))}
        </section>
      )}

      {canWrite && (
        <>
          <form
            onSubmit={saveEvent}
            className="card card-pad"
            style={{ marginBottom: 20 }}
          >
            <div className="sec" style={{ marginBottom: 14 }}>
              {isEditing ? "Edit event" : "Schedule an event"}
            </div>
            <div className="events-form-grid">
              <Field label="Event name">
                <input
                  style={inputStyle}
                  maxLength={200}
                  value={formDraft.name}
                  onChange={(event) => updateDraft("name", event.target.value)}
                  placeholder="e.g. Spring service"
                  required
                />
              </Field>
              <Field label="Event type">
                <select
                  style={inputStyle}
                  value={formDraft.eventTypeId}
                  onChange={(event) =>
                    updateDraft("eventTypeId", event.target.value)
                  }
                  required
                >
                  <option value="">Select type…</option>
                  {eventTypes.map((eventType) => (
                    <option key={eventType.id} value={eventType.id}>
                      {eventType.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Starts">
                <input
                  style={inputStyle}
                  type="date"
                  value={formDraft.startDate}
                  onChange={(event) =>
                    updateDraft("startDate", event.target.value)
                  }
                />
              </Field>
              <Field label="Ends">
                <input
                  style={inputStyle}
                  type="date"
                  value={formDraft.endDate}
                  onChange={(event) =>
                    updateDraft("endDate", event.target.value)
                  }
                />
              </Field>
            </div>
            <div
              className="row events-notes-row"
              style={{ gap: 12, alignItems: "end", marginTop: 12 }}
            >
              <Field label="Notes">
                <input
                  style={inputStyle}
                  maxLength={2000}
                  value={formDraft.notes}
                  onChange={(event) => updateDraft("notes", event.target.value)}
                  placeholder="Optional context for operators"
                />
              </Field>
              <button
                className="btn btn-primary"
                type="submit"
                disabled={createEvent.isPending || updateEvent.isPending}
              >
                {createEvent.isPending || updateEvent.isPending
                  ? "Saving…"
                  : isEditing
                    ? "Save changes"
                    : "Schedule event"}
              </button>
              {isEditing && (
                <button
                  className="btn btn-ghost"
                  type="button"
                  onClick={resetEditor}
                >
                  Cancel
                </button>
              )}
            </div>
          </form>
        </>
      )}

      {eventsQuery.isLoading && <p className="faint">Loading events…</p>}
      {eventsQuery.isError && (
        <p className="faint">
          Could not load events.{" "}
          <button
            className="btn btn-ghost btn-sm"
            type="button"
            onClick={() => eventsQuery.refetch()}
          >
            Retry
          </button>
        </p>
      )}
      {!eventsQuery.isLoading &&
        !eventsQuery.isError &&
        events.length === 0 && (
          <div className="card card-pad" style={{ textAlign: "center" }}>
            <p style={{ fontWeight: 700 }}>
              No {includeInactive ? "" : "active "}events
            </p>
            <p className="faint" style={{ marginTop: 4 }}>
              {canWrite
                ? "Schedule the first event above."
                : "No events are scheduled for this centre."}
            </p>
          </div>
        )}
      {events.length > 0 && (
        <div className="card" style={{ overflowX: "auto" }}>
          <table className="tbl">
            <thead>
              <tr>
                <th>Event</th>
                <th>Type</th>
                <th>Schedule</th>
                <th>Status</th>
                {canWrite && <th />}
              </tr>
            </thead>
            <tbody>
              {events.map((event) => (
                <tr key={event.id}>
                  <td>
                    <div style={{ fontWeight: 700, color: "var(--ink)" }}>
                      {event.name}
                    </div>
                    {event.notes && (
                      <div className="faint" style={{ marginTop: 3 }}>
                        {event.notes}
                      </div>
                    )}
                  </td>
                  <td>
                    {eventTypes.find((type) => type.id === event.event_type_id)
                      ?.name ?? "Unknown type"}
                  </td>
                  <td className="tnum">{formatSchedule(event)}</td>
                  <td>
                    <Badge kind={event.is_active ? "ok" : "gray"}>
                      {event.is_active ? "Active" : "Inactive"}
                    </Badge>
                  </td>
                  {canWrite && (
                    <td>
                      <div
                        className="row"
                        style={{ gap: 4, justifyContent: "flex-end" }}
                      >
                        <button
                          className="btn btn-ghost btn-sm"
                          type="button"
                          onClick={() => startEditing(event)}
                        >
                          Edit
                        </button>
                        <button
                          className="btn btn-ghost btn-sm"
                          type="button"
                          onClick={() => toggleActive(event)}
                          disabled={updateEvent.isPending}
                        >
                          {event.is_active ? "Deactivate" : "Reactivate"}
                        </button>
                      </div>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(page > 0 || events.length === PAGE_SIZE) && (
        <div
          className="row"
          style={{ justifyContent: "space-between", marginTop: 12 }}
        >
          <button
            className="btn btn-ghost btn-sm"
            type="button"
            disabled={page === 0}
            onClick={() =>
              setPagination({ centreId, page: Math.max(0, page - 1) })
            }
          >
            Previous
          </button>
          <span className="faint" style={{ fontSize: 12.5 }}>
            Page {page + 1}
          </span>
          <button
            className="btn btn-ghost btn-sm"
            type="button"
            disabled={events.length < PAGE_SIZE}
            onClick={() => setPagination({ centreId, page: page + 1 })}
          >
            Next
          </button>
        </div>
      )}
      <ReasonDialog
        open={renameTarget !== null}
        onOpenChange={(open) => {
          if (!open) setRenameTarget(null);
        }}
        title="Rename event type"
        description={
          renameTarget ? `Choose a new name for ${renameTarget.name}.` : ""
        }
        reasonLabel="New event type name"
        placeholder="Enter event type name"
        confirmLabel="Rename"
        pending={updateEventType.isPending}
        onConfirm={renameEventType}
      />
    </div>
  );
}

function formatSchedule(event: EventRecord): string {
  const start = formatDisplayDate(event.start_date);
  const end = formatDisplayDate(event.end_date);
  if (!start && !end) return "Open dates";
  if (!end) return `${start} onwards`;
  if (!start) return `Until ${end}`;
  if (event.start_date === event.end_date) return start;
  return `${start} to ${end}`;
}
