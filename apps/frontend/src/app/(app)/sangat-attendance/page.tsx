"use client";

/**
 * Sangat Attendance — manually-entered aggregate congregation headcounts per
 * satsang date (cars, adults/children by zone). Not per-person: the legacy
 * system never tracked individual congregation attendance, only totals.
 */
import * as React from "react";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { Can } from "@/components/can";
import { Field, inputStyle } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { Pagination } from "@/components/pagination";
import {
  downloadSangatAttendanceCsv,
  useCreateSangatAttendance,
  useSangatAttendance,
  useSangatEvents,
  useUpdateSangatAttendance,
  type SangatAttendanceRecord,
} from "@/lib/sangat-attendance-api";
import { formatDisplayDate, getTodayIsoDate } from "@/lib/utils";
import { withTotpStepUp } from "@/lib/with-totp-step-up";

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

type NumberFieldKey = Exclude<
  keyof FormState,
  "event_id" | "attendance_date" | "comments"
>;

const FIELD_LABELS: Record<NumberFieldKey, string> = {
  cars: "Cars",
  adults_main_hall: "Adults — main hall",
  adults_family_area: "Adults — family area",
  children_family_area: "Children — family area",
  children_story_time: "Children — story time",
  children_life_talk: "Children — life talk",
  sangat_in_buses: "Sangat in buses",
};

// Column order of the entries table below. The header cells depend on it.
const NUMBER_FIELDS: { key: NumberFieldKey; label: string }[] = (
  [
    "cars",
    "adults_main_hall",
    "adults_family_area",
    "children_family_area",
    "children_story_time",
    "children_life_talk",
    "sangat_in_buses",
  ] as NumberFieldKey[]
).map((key) => ({ key, label: FIELD_LABELS[key] }));

// Entry-form rows: counts grouped the way they are collected on the day.
const FORM_FIELD_ROWS: NumberFieldKey[][] = [
  ["adults_main_hall", "adults_family_area"],
  ["children_family_area", "children_story_time", "children_life_talk"],
  ["cars", "sangat_in_buses"],
];

const formRowStyle: React.CSSProperties = {
  gap: 14,
  flexWrap: "wrap",
  alignItems: "flex-end",
};
const PAGE_SIZE = 100;
const MAX_ATTENDANCE_OFFSET = 100_000;
const MAX_ATTENDANCE_ITEMS = MAX_ATTENDANCE_OFFSET + PAGE_SIZE;

function emptyForm(eventId: string, timeZone?: string): FormState {
  return {
    event_id: eventId,
    attendance_date: getTodayIsoDate(timeZone),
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

async function exportErrorDetail(error: unknown): Promise<string | undefined> {
  const data = (error as { response?: { data?: unknown } })?.response?.data;
  if (!(data instanceof Blob)) return undefined;
  try {
    const payload = JSON.parse(await data.text()) as { detail?: unknown };
    return typeof payload.detail === "string" ? payload.detail : undefined;
  } catch {
    return undefined;
  }
}

export default function SangatAttendancePage() {
  const { centre, centreId } = useCentre();
  const today = getTodayIsoDate(centre?.timezone);
  const [centreState, setCentreState] = React.useState({
    centreId,
    version: 0,
  });
  const currentCentreState =
    centreState.centreId === centreId
      ? centreState
      : { centreId, version: centreState.version + 1 };
  const currentCentreVersion = currentCentreState.version;
  const [pageState, setPageState] = React.useState({
    centreId,
    centreVersion: currentCentreVersion,
    page: 0,
  });
  const page =
    pageState.centreId === centreId &&
    pageState.centreVersion === currentCentreVersion
      ? pageState.page
      : 0;
  const {
    data: events = [],
    isLoading: eventsLoading,
    isError: eventsError,
    refetch: refetchEvents,
  } = useSangatEvents(centreId);
  const { data, isLoading, isFetching } = useSangatAttendance(
    centreId,
    undefined,
    undefined,
    page * PAGE_SIZE,
    PAGE_SIZE,
  );
  const create = useCreateSangatAttendance();
  const [exportFrom, setExportFrom] = React.useState("");
  const [exportTo, setExportTo] = React.useState("");
  const [editingState, setEditingState] = React.useState({
    centreId,
    centreVersion: currentCentreVersion,
    id: null as string | null,
  });
  const editingId =
    editingState.centreId === centreId &&
    editingState.centreVersion === currentCentreVersion
      ? editingState.id
      : null;
  const setEditingId = (id: string | null) =>
    setEditingState({ centreId, centreVersion: currentCentreVersion, id });

  // Default to the centre's "Regular Satsang {name}" event when present, else
  // the first eligible Satsang event for the centre.
  const defaultEventId = React.useMemo(() => {
    if (!events.length) return "";
    const match = events.find(
      (e) => e.name === `Regular Satsang ${centre?.name ?? ""}`,
    );
    return (match ?? events[0]).id;
  }, [events, centre?.name]);

  const [formState, setFormState] = React.useState(() => ({
    centreId,
    centreVersion: currentCentreVersion,
    form: emptyForm("", centre?.timezone),
    dateTouched: false,
  }));
  if (centreState.centreId !== centreId) {
    setCentreState(currentCentreState);
    setPageState({ centreId, centreVersion: currentCentreVersion, page: 0 });
    setEditingState({
      centreId,
      centreVersion: currentCentreVersion,
      id: null,
    });
    setFormState({
      centreId,
      centreVersion: currentCentreVersion,
      form: emptyForm("", centre?.timezone),
      dateTouched: false,
    });
  }
  const form =
    formState.centreId === centreId &&
    formState.centreVersion === currentCentreVersion
      ? formState.form
      : emptyForm("", centre?.timezone);
  const dateTouched =
    formState.centreId === centreId &&
    formState.centreVersion === currentCentreVersion &&
    formState.dateTouched;
  const attendanceDate = dateTouched ? form.attendance_date : today;

  // Derived, not stored: a selection made before the events loaded — or under a
  // previously selected centre — must never survive into another centre's list.
  const selectedEventId = events.some((e) => e.id === form.event_id)
    ? form.event_id
    : defaultEventId;

  const set = (key: keyof FormState, value: string) =>
    setFormState((current) => ({
      centreId,
      centreVersion: currentCentreVersion,
      form: {
        ...(current.centreId === centreId &&
        current.centreVersion === currentCentreVersion
          ? current.form
          : emptyForm("", centre?.timezone)),
        [key]: value,
      },
      dateTouched:
        current.centreId === centreId &&
        current.centreVersion === currentCentreVersion &&
        current.dateTouched,
    }));

  const setAttendanceDateTouched = () =>
    setFormState((current) => ({
      centreId,
      centreVersion: currentCentreVersion,
      form:
        current.centreId === centreId &&
        current.centreVersion === currentCentreVersion
          ? current.form
          : emptyForm("", centre?.timezone),
      dateTouched: true,
    }));

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedEventId) {
      toast.error("No event selected");
      return;
    }
    if (!centreId) {
      toast.error("No centre selected");
      return;
    }
    if (attendanceDate > today) {
      toast.error("Attendance date cannot be in the future");
      return;
    }
    const submittedCentreVersion = currentCentreVersion;
    create.mutate(
      {
        centre_id: centreId,
        event_id: selectedEventId,
        attendance_date: attendanceDate,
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
          setFormState((current) =>
            current.centreId === centreId &&
            current.centreVersion === submittedCentreVersion
              ? {
                  centreId,
                  centreVersion: submittedCentreVersion,
                  form: emptyForm(defaultEventId, centre?.timezone),
                  dateTouched: false,
                }
              : current,
          );
        },
        onError: (err: unknown) => {
          const detail = (err as { response?: { data?: { detail?: string } } })
            ?.response?.data?.detail;
          toast.error(
            typeof detail === "string" ? detail : "Could not record attendance",
          );
        },
      },
    );
  };

  const items = data?.items ?? [];
  const visibleAttendanceTotal = Math.min(
    data?.total ?? 0,
    MAX_ATTENDANCE_ITEMS,
  );

  const [downloading, setDownloading] = React.useState(false);
  async function handleDownloadCsv() {
    if (exportFrom && exportTo && exportFrom > exportTo) {
      toast.error("Export start date must not be after end date");
      return;
    }
    setDownloading(true);
    try {
      await withTotpStepUp(() =>
        downloadSangatAttendanceCsv(
          centreId,
          exportFrom || undefined,
          exportTo || undefined,
        ),
      );
    } catch (error: unknown) {
      toast.error((await exportErrorDetail(error)) ?? "Could not download CSV");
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
        <Can permission="sangat_attendance.export" centreId={centreId}>
          <div
            className="row"
            style={{ gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}
          >
            <Field label="Export from">
              <input
                type="date"
                style={{ ...inputStyle, width: 150 }}
                value={exportFrom}
                onChange={(e) => setExportFrom(e.target.value)}
                max={today}
              />
            </Field>
            <Field label="Export to">
              <input
                type="date"
                style={{ ...inputStyle, width: 150 }}
                value={exportTo}
                onChange={(e) => setExportTo(e.target.value)}
                max={today}
              />
            </Field>
            <button
              className="btn btn-ghost"
              onClick={handleDownloadCsv}
              disabled={downloading}
            >
              <Icon name="download" />{" "}
              {downloading ? "Downloading…" : "Download CSV"}
            </button>
          </div>
        </Can>
      </div>

      <form
        onSubmit={submit}
        className="card card-pad"
        style={{
          marginBottom: 18,
          display: "flex",
          flexDirection: "column",
          gap: 16,
        }}
      >
        <div className="row" style={formRowStyle}>
          <Field label="Date">
            <input
              type="date"
              style={inputStyle}
              value={attendanceDate}
              onChange={(e) => {
                setAttendanceDateTouched();
                set("attendance_date", e.target.value);
              }}
              max={today}
              required
            />
          </Field>
          <Field label="Event">
            <select
              style={{ ...inputStyle, minWidth: 260 }}
              value={selectedEventId}
              onChange={(e) => set("event_id", e.target.value)}
              disabled={!events.length}
            >
              {events.map((ev) => (
                <option key={ev.id} value={ev.id}>
                  {ev.name}
                </option>
              ))}
            </select>
          </Field>
        </div>
        {FORM_FIELD_ROWS.map((keys) => (
          <div key={keys[0]} className="row" style={formRowStyle}>
            {keys.map((key) => (
              <Field key={key} label={FIELD_LABELS[key]}>
                <input
                  type="number"
                  min={0}
                  style={{ ...inputStyle, width: 120 }}
                  value={form[key]}
                  onChange={(e) => set(key, e.target.value)}
                />
              </Field>
            ))}
          </div>
        ))}
        <div className="row" style={formRowStyle}>
          <Field label="Comments">
            <input
              type="text"
              style={{ ...inputStyle, minWidth: 320 }}
              value={form.comments}
              onChange={(e) => set("comments", e.target.value)}
              maxLength={250}
            />
          </Field>
        </div>
        <div className="row" style={formRowStyle}>
          <button
            className="btn btn-primary"
            type="submit"
            disabled={create.isPending || !selectedEventId}
          >
            {create.isPending ? "Saving…" : "Record attendance"}
          </button>
        </div>
        {eventsError ? (
          <p
            role="alert"
            className="faint"
            style={{ fontSize: 13, margin: "12px 0 0" }}
          >
            Could not load attendance events.{" "}
            <button
              className="btn btn-ghost"
              type="button"
              onClick={() => refetchEvents()}
            >
              Retry
            </button>
          </p>
        ) : (
          !eventsLoading &&
          events.length === 0 && (
            <p className="faint" style={{ fontSize: 13, margin: "12px 0 0" }}>
              No active Satsang event exists for this centre yet. Add one under
              Settings → Events, then record attendance against it.
            </p>
          )
        )}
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
                  maxDate={today}
                  onDone={() => setEditingId(null)}
                />
              ) : (
                <tr key={r.id}>
                  <td>{formatDisplayDate(r.attendance_date) ?? "—"}</td>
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
      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={visibleAttendanceTotal}
        isFetching={isFetching}
        onPage={(nextPage) => {
          setEditingId(null);
          setPageState({
            centreId,
            centreVersion: currentCentreVersion,
            page: nextPage,
          });
        }}
        style={{ marginTop: 12 }}
      />
      {(data?.total ?? 0) > MAX_ATTENDANCE_ITEMS && (
        <p className="faint" style={{ fontSize: 13, margin: "12px 0 0" }}>
          Browse is limited to the most recent{" "}
          {MAX_ATTENDANCE_ITEMS.toLocaleString()} entries. Use the CSV date
          range for older records.
        </p>
      )}
    </div>
  );
}

function EditRow({
  record,
  maxDate,
  onDone,
}: {
  record: SangatAttendanceRecord;
  maxDate: string;
  onDone: () => void;
}) {
  const [form, setForm] = React.useState<FormState>(() => recordToForm(record));
  const update = useUpdateSangatAttendance(record.id);
  const set = (key: keyof FormState, value: string) =>
    setForm((f) => ({ ...f, [key]: value }));

  const save = () => {
    if (!form.attendance_date) {
      toast.error("Attendance date is required");
      return;
    }
    if (form.attendance_date > maxDate) {
      toast.error("Attendance date cannot be in the future");
      return;
    }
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
          max={maxDate}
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
          maxLength={250}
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
