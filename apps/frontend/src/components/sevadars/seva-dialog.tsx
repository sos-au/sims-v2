"use client";

/**
 * Add / Edit seva — Dialog with explicit Event context (Spec 06), then a
 * dependent taxonomy picker (Category -> Area -> Sub-area leaf) filtered by
 * that event's type. Role, start date, comments, and — in edit mode — end
 * date + status.
 * Create posts ``event_id`` + leaf ``seva_area_id``. Edit keeps the existing
 * event (read-only) and only allows area changes within that event type.
 * Admin-noise categories (Attendance Register, Master Tour) are excluded.
 */
import * as React from "react";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { inputStyle } from "@/components/primitives";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { useSevaAreaFullTree } from "@/lib/areas-api";
import { useEvents } from "@/lib/events-api";
import { useCreateSeva, useUpdateSeva } from "@/lib/seva-api";
import type { SevaAreaNode, SevaRecord, SevaRole } from "@/lib/api-types";
import { useCentre } from "@/components/centre-context";
import { getTodayIsoDate } from "@/lib/utils";

/**
 * Admin-noise names — never offered in the picker, at either the category or
 * area level. "Attendance Register" is a depth-1 area under Administration,
 * written by check-in rather than assigned as seva.
 *
 * The "Master Tour" category is offered: seva is assigned under it for Master
 * Tour events, and withholding it left demand raised there permanently
 * unfillable, so its allocated count could never move off zero.
 */
const EXCLUDED_NAMES = new Set(["Attendance Register"]);

/** Role options: ground label -> enum value. */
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

/** Mirrors COMMENTS_MAX_LENGTH in app/services/seva_service.py. */
const COMMENTS_MAX_LENGTH = 500;

const STATUS_OPTIONS: { value: string; label: string }[] = [
  { value: "ACTIVE", label: "Active" },
  { value: "INACTIVE", label: "Inactive" },
  { value: "CLOSED", label: "Closed" },
];

function todayISO(timeZone?: string): string {
  return getTodayIsoDate(timeZone);
}

function Field({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <label className="col" style={{ gap: 6 }}>
      <span
        style={{ fontSize: 12.5, fontWeight: 700, color: "var(--ink-soft)" }}
      >
        {label}
      </span>
      {children}
    </label>
  );
}

export function SevaDialog({
  open,
  onOpenChange,
  sevadarId,
  timeZone,
  /** Present => edit mode; absent => add mode. */
  seva,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  sevadarId: string;
  timeZone?: string;
  seva?: SevaRecord | null;
}) {
  const { centreId } = useCentre();
  const { data: tree = [] } = useSevaAreaFullTree(undefined, centreId);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <SevaDialogBody
          key={seva?.id ?? "new"}
          onOpenChange={onOpenChange}
          seva={seva}
          sevadarId={sevadarId}
          timeZone={timeZone}
          tree={tree}
        />
      )}
    </Dialog>
  );
}

/** Resolve category/area/leaf ids for the dependent picker (exported for tests). */
export function initialSelection(
  seva: SevaRecord | null | undefined,
  tree: SevaAreaNode[],
  today: string,
) {
  if (!seva) {
    return {
      areaId: "",
      categoryId: "",
      comments: "",
      endDate: "",
      leafId: "",
      role: "SEVADAR",
      startDate: today,
      statusVal: "ACTIVE",
    };
  }

  let categoryId = "";
  let areaId = "";
  for (const category of tree) {
    for (const area of category.children ?? []) {
      if (area.id === seva.seva_area_id) {
        categoryId = category.id;
        areaId = area.id;
        break;
      }
      for (const subArea of area.children ?? []) {
        if (subArea.id === seva.seva_area_id) {
          categoryId = category.id;
          areaId = area.id;
        }
      }
    }
  }

  return {
    areaId,
    categoryId,
    comments: seva.comments ?? "",
    endDate: seva.end_date ?? "",
    leafId: seva.seva_area_id,
    role: seva.role,
    startDate: seva.start_date ?? "",
    statusVal: seva.status,
  };
}

function SevaDialogBody({
  onOpenChange,
  seva,
  sevadarId,
  timeZone,
  tree,
}: {
  onOpenChange: (v: boolean) => void;
  seva?: SevaRecord | null;
  sevadarId: string;
  timeZone?: string;
  tree: SevaAreaNode[];
}) {
  const isEdit = !!seva;
  const { centre, centreId } = useCentre();
  const { data: events = [] } = useEvents(centreId, false, true, 0, 500);
  const create = useCreateSeva(sevadarId);
  const update = useUpdateSeva(sevadarId);
  const saving = create.isPending || update.isPending;
  const today = todayISO(timeZone ?? centre?.timezone);
  const initial = initialSelection(seva, tree, today);

  const [eventId, setEventId] = React.useState(seva?.event_id ?? "");
  const [categoryId, setCategoryId] = React.useState(initial.categoryId);
  const [areaId, setAreaId] = React.useState(initial.areaId);
  const [leafId, setLeafId] = React.useState(initial.leafId);
  const [role, setRole] = React.useState<SevaRole>(initial.role as SevaRole);
  const [startDate, setStartDate] = React.useState(initial.startDate);
  const [startDateTouched, setStartDateTouched] = React.useState(false);
  const [endDate, setEndDate] = React.useState(initial.endDate);
  const [statusVal, setStatusVal] = React.useState(initial.statusVal);
  const [comments, setComments] = React.useState(initial.comments);
  const effectiveStartDate = !isEdit && !startDateTouched ? today : startDate;

  const selectedEvent = events.find((ev) => ev.id === eventId) ?? null;
  let eventTypeId: string | null = selectedEvent?.event_type_id ?? null;
  if (!eventTypeId && seva?.seva_area_id) {
    // Edit: derive type from the assigned leaf while the events list loads.
    for (const category of tree) {
      for (const area of category.children ?? []) {
        if (area.id === seva.seva_area_id) {
          eventTypeId = category.event_type_id;
          break;
        }
        for (const subArea of area.children ?? []) {
          if (subArea.id === seva.seva_area_id) {
            eventTypeId = category.event_type_id;
            break;
          }
        }
        if (eventTypeId) break;
      }
      if (eventTypeId) break;
    }
  }

  // Taxonomy constrained by the explicit Event's type (Spec 06).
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

  const onEvent = (id: string) => {
    setEventId(id);
    setCategoryId("");
    setAreaId("");
    setLeafId("");
  };
  const onCategory = (id: string) => {
    setCategoryId(id);
    setAreaId("");
    setLeafId("");
  };
  const onArea = (id: string) => {
    setAreaId(id);
    setLeafId("");
  };

  const onSave = () => {
    if (!isEdit && !eventId) {
      feedback.error("Select an event");
      return;
    }
    if (!leafId) {
      feedback.error("Pick a category, area and sub-area");
      return;
    }
    if (effectiveStartDate && endDate && endDate < effectiveStartDate) {
      feedback.error("End date must be on or after start date");
      return;
    }
    if (isEdit && statusVal === "CLOSED" && !endDate) {
      feedback.error("Closed seva needs an end date");
      return;
    }
    if (isEdit && seva) {
      update.mutate(
        {
          sevaId: seva.id,
          body: {
            seva_area_id: leafId,
            role,
            start_date: effectiveStartDate || null,
            end_date: endDate || null,
            status: statusVal,
            comments: comments.trim() || null,
          },
        },
        {
          onSuccess: () => {
            feedback.success("Seva updated");
            onOpenChange(false);
          },
          onError: (e) =>
            feedback.errorFrom(e, {
              title: "Could not update the seva",
              description: "Try again.",
            }),
        },
      );
    } else {
      create.mutate(
        {
          event_id: eventId,
          seva_area_id: leafId,
          role,
          start_date: effectiveStartDate || null,
          comments: comments.trim() || null,
        },
        {
          onSuccess: () => {
            feedback.success("Seva added");
            onOpenChange(false);
          },
          onError: (e) =>
            feedback.errorFrom(e, {
              title: "Could not add the seva",
              description: "Try again.",
            }),
        },
      );
    }
  };

  const eventLabel =
    selectedEvent?.name ?? seva?.event_name ?? "Selected event";

  return (
    <DialogContent
      showCloseButton={false}
      className="p-0 sm:max-w-[560px] overflow-hidden gap-0"
    >
      <div
        className="card-pad"
        style={{ borderBottom: "1px solid var(--line)" }}
      >
        <div className="row" style={{ justifyContent: "space-between" }}>
          <div>
            <h2 className="sec" style={{ fontSize: 17 }}>
              {isEdit ? "Edit seva" : "Add seva"}
            </h2>
            <div className="sec-sub" style={{ marginTop: 3 }}>
              {isEdit
                ? "Update this seva assignment"
                : "Select an event, then assign a seva area for that event type"}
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
        <div className="col" style={{ gap: 14 }}>
          <Field label="Event">
            {isEdit ? (
              <div
                style={{
                  ...inputStyle,
                  display: "flex",
                  alignItems: "center",
                  minHeight: 40,
                }}
              >
                {eventLabel}
              </div>
            ) : (
              <select
                style={inputStyle}
                value={eventId}
                onChange={(e) => onEvent(e.target.value)}
              >
                <option value="">Select event…</option>
                {events.map((ev) => (
                  <option key={ev.id} value={ev.id}>
                    {ev.name}
                  </option>
                ))}
              </select>
            )}
          </Field>

          <Field label="Category">
            <select
              style={inputStyle}
              value={categoryId}
              onChange={(e) => onCategory(e.target.value)}
              disabled={!eventTypeId}
            >
              <option value="">
                {eventTypeId ? "Select category…" : "Select an event first"}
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
              onChange={(e) => onArea(e.target.value)}
              disabled={!categoryId}
            >
              <option value="">
                {categoryId ? "Select area…" : "Pick a category first"}
              </option>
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
              onChange={(e) => setLeafId(e.target.value)}
              disabled={!areaId}
            >
              <option value="">
                {areaId ? "Select sub-area…" : "Pick an area first"}
              </option>
              {subAreas.map((sub) => (
                <option key={sub.id} value={sub.id}>
                  {sub.name}
                </option>
              ))}
            </select>
          </Field>

          <Field label="Role">
            <select
              style={inputStyle}
              value={role}
              onChange={(e) => {
                const selectedRole = ROLE_OPTIONS.find(
                  (option) => option.value === e.target.value,
                )?.value;
                if (selectedRole !== undefined) setRole(selectedRole);
              }}
            >
              {ROLE_OPTIONS.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
          </Field>

          <div
            style={{
              display: "grid",
              gridTemplateColumns: isEdit ? "1fr 1fr" : "1fr",
              gap: 14,
            }}
          >
            <Field label="Start date">
              <input
                style={inputStyle}
                type="date"
                value={effectiveStartDate}
                onChange={(e) => {
                  setStartDateTouched(true);
                  setStartDate(e.target.value);
                }}
              />
            </Field>
            {isEdit && (
              <Field label="End date">
                <input
                  style={inputStyle}
                  type="date"
                  value={endDate}
                  min={effectiveStartDate || undefined}
                  onChange={(e) => setEndDate(e.target.value)}
                />
              </Field>
            )}
          </div>

          {isEdit && (
            <Field label="Status">
              <select
                style={inputStyle}
                value={statusVal}
                onChange={(e) => setStatusVal(e.target.value)}
              >
                {STATUS_OPTIONS.map((st) => (
                  <option key={st.value} value={st.value}>
                    {st.label}
                  </option>
                ))}
              </select>
            </Field>
          )}

          <div style={{ gridColumn: "1 / -1" }}>
            <Field label="Comments">
              <textarea
                aria-label="Comments"
                style={{ ...inputStyle, minHeight: 72, resize: "vertical" }}
                value={comments}
                maxLength={COMMENTS_MAX_LENGTH}
                placeholder="Optional note about this seva"
                onChange={(e) => setComments(e.target.value)}
              />
              <span
                className="muted"
                aria-hidden="true"
                style={{
                  fontSize: 12,
                  color: "var(--ink-soft)",
                  alignSelf: "flex-end",
                }}
              >
                {comments.length}/{COMMENTS_MAX_LENGTH}
              </span>
            </Field>
          </div>
        </div>
      </div>

      <div className="card-pad" style={{ borderTop: "1px solid var(--line)" }}>
        <div className="row" style={{ justifyContent: "flex-end", gap: 10 }}>
          <button
            className="btn btn-ghost"
            onClick={() => onOpenChange(false)}
            disabled={saving}
          >
            Cancel
          </button>
          <button
            className="btn btn-primary"
            onClick={onSave}
            disabled={saving}
          >
            <Icon name="check" />{" "}
            {saving ? "Saving…" : isEdit ? "Save changes" : "Add seva"}
          </button>
        </div>
      </div>
    </DialogContent>
  );
}
