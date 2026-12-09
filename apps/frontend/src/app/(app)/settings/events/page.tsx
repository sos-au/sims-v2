"use client";

import {
  ActionButton as SimsActionButton,
  FormSurface as SimsFormSurface,
  RecordsTable as SimsRecordsTable,
  SectionSurface as SimsSectionSurface,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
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
  const { centre, centreId, centres, isAllCentres } = useCentre();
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
  const scopeKey = isAllCentres ? "__all__" : centreId;
  const [pagination, setPagination] = React.useState<{
    scopeKey: string | null;
    page: number;
  }>({ scopeKey: null, page: 0 });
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
  const page = pagination.scopeKey === scopeKey ? pagination.page : 0;
  const isEditing =
    editingEventId !== null && (isAllCentres || editingCentreId === centreId);
  const formDraft = editingEventId !== null && !isEditing ? emptyDraft : draft;

  const canRead = canInCentre("event.read", centreId);
  const canWrite = canInCentre("event.write", centreId);
  const canWriteEditing = canInCentre("event.write", editingCentreId);
  const showEditor = isEditing
    ? canWriteEditing
    : Boolean(centreId) && canWrite;
  const centreNameById = React.useMemo(
    () => new Map(centres.map((c) => [c.id, c.name])),
    [centres],
  );
  const eventsQuery = useEvents(
    centreId,
    true,
    canRead,
    page * PAGE_SIZE,
    PAGE_SIZE,
    isAllCentres,
  );
  const createEvent = useCreateEvent(centreId);
  const updateEvent = useUpdateEvent(centreId);
  const events = eventsQuery.data ?? [];

  // Reset the editor when the centre switcher scope changes (render-time
  // adjust — avoids cascading setState-in-effect lint).
  const [editorScopeKey, setEditorScopeKey] = React.useState(scopeKey);
  if (editorScopeKey !== scopeKey) {
    setEditorScopeKey(scopeKey);
    setEditingEventId(null);
    setEditingCentreId(null);
    setDraft(emptyDraft);
  }

  if (meLoading) return null;

  if (!canRead) {
    return (
      <SimsSurface
        className="card card-pad"
        style={{ maxWidth: 560, margin: "40px auto" }}
      >
        <h1 className="title">Events</h1>
        <p className="faint" style={{ marginTop: 8 }}>
          You need <code>event.read</code> to view events for this centre.
        </p>
      </SimsSurface>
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
    setEditingCentreId(event.centre_id);
    setDraft(draftFromEvent(event));
  }

  async function saveEvent(event: React.FormEvent) {
    event.preventDefault();
    if (!formDraft.name.trim() || !formDraft.eventTypeId) {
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
        if (!centreId) {
          feedback.error("Select a centre before scheduling an event");
          return;
        }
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
        event.is_active ? "Event deactivated" : "Event activated",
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
    <div className="page fade-in field-sheet field-sheet-list settings-list-page">
      <div className="page-head">
        <div>
          <h1 className="title">Events</h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            Scheduled events for{" "}
            {isAllCentres
              ? "all centres you can access"
              : (centre?.name ?? "the selected centre")}
            . Active events feed attendance and seva planning.
          </p>
        </div>
      </div>
      {canManageEventTypes && (
        <SimsSectionSurface
          className="card card-pad"
          style={{ marginBottom: 18 }}
        >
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
            <SimsActionButton
              className="btn btn-primary btn-sm"
              type="submit"
              disabled={createEventType.isPending}
            >
              Create event type
            </SimsActionButton>
          </form>
          {(eventTypesAdmin.data ?? []).map((eventType) => (
            <div
              key={eventType.id}
              className="row"
              style={{ gap: 8, alignItems: "center", marginTop: 6 }}
            >
              <span style={{ flex: 1 }}>{eventType.name}</span>
              {!eventType.is_active && <span className="faint">Inactive</span>}
              <SimsActionButton
                className="btn btn-ghost btn-sm"
                type="button"
                onClick={() => setRenameTarget(eventType)}
              >
                Rename
              </SimsActionButton>
              <SimsActionButton
                className="btn btn-ghost btn-sm"
                type="button"
                onClick={() =>
                  updateEventType.mutate({
                    eventTypeId: eventType.id,
                    body: { is_active: !eventType.is_active },
                  })
                }
              >
                {eventType.is_active ? "Deactivate" : "Activate"}
              </SimsActionButton>
            </div>
          ))}
        </SimsSectionSurface>
      )}

      {isAllCentres && !isEditing && (
        <p className="faint" style={{ marginBottom: 16, fontSize: 13 }}>
          Select a centre in the switcher to schedule a new event. You can still
          edit or activate events from the list below.
        </p>
      )}

      {showEditor && (
        <>
          <SimsFormSurface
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
              <SimsActionButton
                className="btn btn-primary"
                type="submit"
                disabled={createEvent.isPending || updateEvent.isPending}
              >
                {createEvent.isPending || updateEvent.isPending
                  ? "Saving…"
                  : isEditing
                    ? "Save changes"
                    : "Schedule event"}
              </SimsActionButton>
              {isEditing && (
                <SimsActionButton
                  className="btn btn-ghost"
                  type="button"
                  onClick={resetEditor}
                >
                  Cancel
                </SimsActionButton>
              )}
            </div>
          </SimsFormSurface>
        </>
      )}

      {eventsQuery.isLoading && <p className="faint">Loading events…</p>}
      {eventsQuery.isError && (
        <p className="faint">
          Could not load events.{" "}
          <SimsActionButton
            className="btn btn-ghost btn-sm"
            type="button"
            onClick={() => eventsQuery.refetch()}
          >
            Retry
          </SimsActionButton>
        </p>
      )}
      {!eventsQuery.isLoading &&
        !eventsQuery.isError &&
        events.length === 0 && (
          <SimsSurface
            className="card card-pad"
            style={{ textAlign: "center" }}
          >
            <p style={{ fontWeight: 700 }}>No events</p>
            <p className="faint" style={{ marginTop: 4 }}>
              {isAllCentres
                ? "No events are scheduled in centres you can access."
                : canWrite
                  ? "Schedule the first event above."
                  : "No events are scheduled for this centre."}
            </p>
          </SimsSurface>
        )}
      {events.length > 0 && (
        <SimsSurface className="card" style={{ overflowX: "auto" }}>
          <SimsRecordsTable className="tbl">
            <thead>
              <tr>
                {isAllCentres && <th>Centre</th>}
                <th>Event</th>
                <th>Type</th>
                <th>Schedule</th>
                <th>Status</th>
                {(canWrite || isAllCentres) && <th />}
              </tr>
            </thead>
            <tbody>
              {events.map((event) => {
                const rowCanWrite = canInCentre("event.write", event.centre_id);
                return (
                  <tr key={event.id}>
                    {isAllCentres && (
                      <td>
                        {centreNameById.get(event.centre_id) ?? "Unknown"}
                      </td>
                    )}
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
                      {eventTypes.find(
                        (type) => type.id === event.event_type_id,
                      )?.name ?? "Unknown type"}
                    </td>
                    <td className="tnum">{formatSchedule(event)}</td>
                    <td>
                      <Badge kind={event.is_active ? "ok" : "gray"}>
                        {event.is_active ? "Active" : "Inactive"}
                      </Badge>
                    </td>
                    {(canWrite || isAllCentres) && (
                      <td>
                        {rowCanWrite ? (
                          <div
                            className="row"
                            style={{ gap: 4, justifyContent: "flex-end" }}
                          >
                            <SimsActionButton
                              className="btn btn-ghost btn-sm"
                              type="button"
                              onClick={() => startEditing(event)}
                            >
                              Edit
                            </SimsActionButton>
                            <SimsActionButton
                              className="btn btn-ghost btn-sm"
                              type="button"
                              onClick={() => toggleActive(event)}
                              disabled={updateEvent.isPending}
                            >
                              {event.is_active ? "Deactivate" : "Activate"}
                            </SimsActionButton>
                          </div>
                        ) : null}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </SimsRecordsTable>
        </SimsSurface>
      )}
      {(page > 0 || events.length === PAGE_SIZE) && (
        <div
          className="row"
          style={{ justifyContent: "space-between", marginTop: 12 }}
        >
          <SimsActionButton
            className="btn btn-ghost btn-sm"
            type="button"
            disabled={page === 0}
            onClick={() =>
              setPagination({
                scopeKey,
                page: Math.max(0, page - 1),
              })
            }
          >
            Previous
          </SimsActionButton>
          <span className="faint" style={{ fontSize: 12.5 }}>
            Page {page + 1}
          </span>
          <SimsActionButton
            className="btn btn-ghost btn-sm"
            type="button"
            disabled={events.length < PAGE_SIZE}
            onClick={() => setPagination({ scopeKey, page: page + 1 })}
          >
            Next
          </SimsActionButton>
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
