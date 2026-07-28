"use client";

/**
 * Sangat Attendance — manually-entered aggregate congregation headcounts per
 * satsang date (cars, adults/children by zone). Not per-person: the legacy
 * system never tracked individual congregation attendance, only totals.
 */
import * as React from "react";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { Field, inputStyle } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import {
  downloadSangatAttendanceCsv,
  useCreateSangatAttendance,
  useSangatAttendance,
  useSangatEvents,
  useUpdateSangatAttendance,
  type SangatAttendanceRecord,
} from "@/lib/sangat-attendance-api";

const todayStr = () => new Date().toISOString().slice(0, 10);

interface FormState {
  event_id: string;
  attendance_date: string;
  cars: string;
  adults_main_hall: string;
  adults_family_area: string;
  children_family_area: string;
  children_story_time: string;
  children_life_talk: string;
  sangat_in_buses: string;
  comments: string;
}

const NUMBER_FIELDS: { key: keyof FormState; label: string }[] = [
  { key: "cars", label: "Cars" },
  { key: "adults_main_hall", label: "Adults — main hall" },
  { key: "adults_family_area", label: "Adults — family area" },
  { key: "children_family_area", label: "Children — family area" },
  { key: "children_story_time", label: "Children — story time" },
  { key: "children_life_talk", label: "Children — life talk" },
  { key: "sangat_in_buses", label: "Sangat in buses" },
];

function emptyForm(eventId: string): FormState {
  return {
    event_id: eventId,
    attendance_date: todayStr(),
    cars: "0",
    adults_main_hall: "0",
    adults_family_area: "0",
    children_family_area: "0",
    children_story_time: "0",
    children_life_talk: "0",
    sangat_in_buses: "0",
    comments: "",
  };
}

function recordToForm(r: SangatAttendanceRecord): FormState {
  return {
    event_id: r.event_id,
    attendance_date: r.attendance_date,
    cars: String(r.cars),
    adults_main_hall: String(r.adults_main_hall),
    adults_family_area: String(r.adults_family_area),
    children_family_area: String(r.children_family_area),
    children_story_time: String(r.children_story_time),
    children_life_talk: String(r.children_life_talk),
    sangat_in_buses: String(r.sangat_in_buses),
    comments: r.comments ?? "",
  };
}

export default function SangatAttendancePage() {
  const { centre, centreId } = useCentre();
  const { data: events = [] } = useSangatEvents(centreId);
  const { data, isLoading } = useSangatAttendance(centreId);
  const create = useCreateSangatAttendance();
  const [editingId, setEditingId] = React.useState<string | null>(null);

  // Default to the centre's "Regular Satsang {name}" event when present, else
  // the first (and usually only) REGS-type event for the centre.
  const defaultEventId = React.useMemo(() => {
    if (!events.length) return "";
    const match = events.find(
      (e) => e.name === `Regular Satsang ${centre?.name ?? ""}`,
    );
    return (match ?? events[0]).id;
  }, [events, centre?.name]);

  const [form, setForm] = React.useState<FormState>(() => emptyForm(""));
  const [prevDefaultEventId, setPrevDefaultEventId] =
    React.useState(defaultEventId);
  if (defaultEventId !== prevDefaultEventId) {
    setPrevDefaultEventId(defaultEventId);
    setForm((f) => (f.event_id ? f : { ...f, event_id: defaultEventId }));
  }

  const set = (key: keyof FormState, value: string) =>
    setForm((f) => ({ ...f, [key]: value }));

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!form.event_id) {
      toast.error("No event selected");
      return;
    }
    create.mutate(
      {
        event_id: form.event_id,
        attendance_date: form.attendance_date,
        cars: Number(form.cars) || 0,
        adults_main_hall: Number(form.adults_main_hall) || 0,
        adults_family_area: Number(form.adults_family_area) || 0,
        children_family_area: Number(form.children_family_area) || 0,
        children_story_time: Number(form.children_story_time) || 0,
        children_life_talk: Number(form.children_life_talk) || 0,
        sangat_in_buses: Number(form.sangat_in_buses) || 0,
        comments: form.comments || null,
      },
      {
        onSuccess: () => {
          toast.success("Attendance recorded");
          setForm(emptyForm(defaultEventId));
        },
        onError: (err: unknown) => {
          const detail = (err as { response?: { data?: { detail?: string } } })
            ?.response?.data?.detail;
          toast.error(detail || "Could not record attendance");
        },
      },
    );
  };

  const items = data?.items ?? [];

  const [downloading, setDownloading] = React.useState(false);
  async function handleDownloadCsv() {
    setDownloading(true);
    try {
      await downloadSangatAttendanceCsv(centreId);
    } catch {
      toast.error("Could not download CSV");
    } finally {
      setDownloading(false);
    }
  }

  return (
    <div className="page fade-in">
      <div className="page-head">
        <div>
          <h1 className="title">Sangat Attendance</h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            Congregation headcounts{centre ? ` · ${centre.name}` : ""}
          </p>
        </div>
        <button
          className="btn btn-ghost"
          onClick={handleDownloadCsv}
          disabled={downloading}
        >
          <Icon name="download" />{" "}
          {downloading ? "Downloading…" : "Download CSV"}
        </button>
      </div>

      <form
        onSubmit={submit}
        className="card card-pad"
        style={{ marginBottom: 18 }}
      >
        <div
          className="row"
          style={{ gap: 14, flexWrap: "wrap", alignItems: "flex-end" }}
        >
          <Field label="Date">
            <input
              type="date"
              style={inputStyle}
              value={form.attendance_date}
              onChange={(e) => set("attendance_date", e.target.value)}
              required
            />
          </Field>
          {events.length > 1 && (
            <Field label="Event">
              <select
                style={inputStyle}
                value={form.event_id}
                onChange={(e) => set("event_id", e.target.value)}
              >
                {events.map((ev) => (
                  <option key={ev.id} value={ev.id}>
                    {ev.name}
                  </option>
                ))}
              </select>
            </Field>
          )}
          {NUMBER_FIELDS.map((f) => (
            <Field key={f.key} label={f.label}>
              <input
                type="number"
                min={0}
                style={{ ...inputStyle, width: 90 }}
                value={form[f.key]}
                onChange={(e) => set(f.key, e.target.value)}
              />
            </Field>
          ))}
          <Field label="Comments">
            <input
              type="text"
              style={{ ...inputStyle, width: 220 }}
              value={form.comments}
              onChange={(e) => set("comments", e.target.value)}
            />
          </Field>
          <button
            className="btn btn-primary"
            type="submit"
            disabled={create.isPending || !form.event_id}
          >
            {create.isPending ? "Saving…" : "Record attendance"}
          </button>
        </div>
      </form>

      <div className="card" style={{ overflowX: "auto" }}>
        <table className="tbl">
          <thead>
            <tr>
              <th>Date</th>
              <th>Cars</th>
              <th>Main hall</th>
              <th>Family area (ad.)</th>
              <th>Family area (ch.)</th>
              <th>Story time</th>
              <th>Life talk</th>
              <th>Buses</th>
              <th>Total adults</th>
              <th>Total children</th>
              <th>Comments</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={12} className="faint" style={{ padding: 16 }}>
                  Loading…
                </td>
              </tr>
            )}
            {!isLoading && items.length === 0 && (
              <tr>
                <td colSpan={12} className="faint" style={{ padding: 16 }}>
                  No attendance recorded yet.
                </td>
              </tr>
            )}
            {items.map((r) =>
              editingId === r.id ? (
                <EditRow
                  key={r.id}
                  record={r}
                  onDone={() => setEditingId(null)}
                />
              ) : (
                <tr key={r.id}>
                  <td>{r.attendance_date}</td>
                  <td>{r.cars}</td>
                  <td>{r.adults_main_hall}</td>
                  <td>{r.adults_family_area}</td>
                  <td>{r.children_family_area}</td>
                  <td>{r.children_story_time}</td>
                  <td>{r.children_life_talk}</td>
                  <td>{r.sangat_in_buses}</td>
                  <td>{r.total_adults}</td>
                  <td>{r.total_children}</td>
                  <td className="faint">{r.comments}</td>
                  <td>
                    <button
                      className="btn btn-ghost"
                      onClick={() => setEditingId(r.id)}
                    >
                      Edit
                    </button>
                  </td>
                </tr>
              ),
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function EditRow({
  record,
  onDone,
}: {
  record: SangatAttendanceRecord;
  onDone: () => void;
}) {
  const [form, setForm] = React.useState<FormState>(() => recordToForm(record));
  const update = useUpdateSangatAttendance(record.id);
  const set = (key: keyof FormState, value: string) =>
    setForm((f) => ({ ...f, [key]: value }));

  const save = () => {
    update.mutate(
      {
        attendance_date: form.attendance_date,
        cars: Number(form.cars) || 0,
        adults_main_hall: Number(form.adults_main_hall) || 0,
        adults_family_area: Number(form.adults_family_area) || 0,
        children_family_area: Number(form.children_family_area) || 0,
        children_story_time: Number(form.children_story_time) || 0,
        children_life_talk: Number(form.children_life_talk) || 0,
        sangat_in_buses: Number(form.sangat_in_buses) || 0,
        comments: form.comments || null,
      },
      {
        onSuccess: () => {
          toast.success("Entry updated");
          onDone();
        },
        onError: () => toast.error("Could not update entry"),
      },
    );
  };

  return (
    <tr>
      <td>
        <input
          type="date"
          style={{ ...inputStyle, width: 130 }}
          value={form.attendance_date}
          onChange={(e) => set("attendance_date", e.target.value)}
        />
      </td>
      {NUMBER_FIELDS.map((f) => (
        <td key={f.key}>
          <input
            type="number"
            min={0}
            style={{ ...inputStyle, width: 70 }}
            value={form[f.key]}
            onChange={(e) => set(f.key, e.target.value)}
          />
        </td>
      ))}
      <td className="faint">—</td>
      <td className="faint">—</td>
      <td>
        <input
          type="text"
          style={inputStyle}
          value={form.comments}
          onChange={(e) => set("comments", e.target.value)}
        />
      </td>
      <td className="row" style={{ gap: 6 }}>
        <button
          className="btn btn-primary"
          onClick={save}
          disabled={update.isPending}
        >
          Save
        </button>
        <button className="btn btn-ghost" onClick={onDone}>
          Cancel
        </button>
      </td>
    </tr>
  );
}
