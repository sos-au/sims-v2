"use client";

/**
 * Sangat Attendance — manually-entered aggregate congregation headcounts per
 * satsang date (cars, adults/children by zone). Not per-person: the legacy
 * system never tracked individual congregation attendance, only totals.
 * Always recorded against the currently active centre (Spec/design parity —
 * the design has no separate "entry centre" picker; switch centre via the
 * global centre switcher instead).
 */
import {
  ActionButton as SimsActionButton,
  RecordsTable as SimsRecordsTable,
} from "@/components/ui/material-controls";
import * as React from "react";
import { feedback } from "@/lib/feedback";
import { normalizeApiError } from "@/lib/api-error";
import { Icon } from "@/components/icon";
import { Can } from "@/components/can";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";
import { Field, inputStyle } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { Pagination } from "@/components/pagination";
import {
  downloadSangatAttendanceCsv,
  useCreateSangatAttendance,
  useDeleteSangatAttendance,
  useSangatAttendance,
  useUpdateSangatAttendance,
  type SangatAttendanceRecord,
} from "@/lib/sangat-attendance-api";
import { formatDisplayDate, getTodayIsoDate } from "@/lib/utils";
import { withTotpStepUp } from "@/lib/with-totp-step-up";

interface FormState {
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

type NumberFieldKey = Exclude<keyof FormState, "attendance_date" | "comments">;

const FIELD_LABELS: Record<NumberFieldKey, string> = {
  adults_main_hall: "Adults · main hall",
  adults_family_area: "Adults · family area",
  children_family_area: "Children · family area",
  children_story_time: "Children · story time",
  children_life_talk: "Children · life talk",
  cars: "Cars parked",
  sangat_in_buses: "Buses",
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

// Entry-form field order, split into attendance groups while preserving API order.
const HALL_FIELDS: NumberFieldKey[] = [
  "adults_main_hall",
  "adults_family_area",
  "children_family_area",
  "children_story_time",
  "children_life_talk",
];
const TRANSPORT_FIELDS: NumberFieldKey[] = ["cars", "sangat_in_buses"];

const PAGE_SIZE = 100;
const MAX_ATTENDANCE_OFFSET = 100_000;
const MAX_ATTENDANCE_ITEMS = MAX_ATTENDANCE_OFFSET + PAGE_SIZE;

function emptyForm(): FormState {
  return {
    attendance_date: getTodayIsoDate(),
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

/** True when at least one headcount field is a positive number. */
function hasAnyCount(form: FormState): boolean {
  return NUMBER_FIELDS.some((field) => {
    const n = Number(form[field.key]);
    return Number.isFinite(n) && n > 0;
  });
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
  const { centre, centreId, isAllCentres } = useCentre();
  const scopeKey = isAllCentres ? "all" : centreId;
  const [centreState, setCentreState] = React.useState({
    centreId: scopeKey,
    version: 0,
  });
  const currentCentreState =
    centreState.centreId === scopeKey
      ? centreState
      : { centreId: scopeKey, version: centreState.version + 1 };
  const currentCentreVersion = currentCentreState.version;
  const [pageState, setPageState] = React.useState({
    centreId: scopeKey,
    centreVersion: currentCentreVersion,
    page: 0,
  });
  const formRevisionRef = React.useRef(0);
  const page =
    pageState.centreId === scopeKey &&
    pageState.centreVersion === currentCentreVersion
      ? pageState.page
      : 0;
  const { data, isLoading, isFetching } = useSangatAttendance(
    centreId,
    undefined,
    undefined,
    page * PAGE_SIZE,
    PAGE_SIZE,
    isAllCentres,
  );
  const create = useCreateSangatAttendance();
  const remove = useDeleteSangatAttendance();
  const [exportFrom, setExportFrom] = React.useState("");
  const [exportTo, setExportTo] = React.useState("");
  const today = getTodayIsoDate();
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
  const [removeTarget, setRemoveTarget] =
    React.useState<SangatAttendanceRecord | null>(null);

  const [formState, setFormState] = React.useState(() => ({
    centreId,
    centreVersion: currentCentreVersion,
    form: emptyForm(),
    dateTouched: false,
  }));
  // Compare against scopeKey (not centreId): when All is selected, centreId is
  // null while centreState tracks "all", and comparing those would reset every
  // render and infinite-loop.
  if (centreState.centreId !== scopeKey) {
    setCentreState(currentCentreState);
    setPageState({
      centreId: scopeKey,
      centreVersion: currentCentreVersion,
      page: 0,
    });
    setEditingState({
      centreId,
      centreVersion: currentCentreVersion,
      id: null,
    });
    setFormState({
      centreId,
      centreVersion: currentCentreVersion,
      form: emptyForm(),
      dateTouched: false,
    });
  }
  const form =
    formState.centreId === centreId &&
    formState.centreVersion === currentCentreVersion
      ? formState.form
      : emptyForm();
  const dateTouched =
    formState.centreId === centreId &&
    formState.centreVersion === currentCentreVersion &&
    formState.dateTouched;
  const attendanceDate = dateTouched ? form.attendance_date : today;

  const set = (key: keyof FormState, value: string) => {
    formRevisionRef.current += 1;
    setFormState((current) => ({
      centreId,
      centreVersion: currentCentreVersion,
      form: {
        ...(current.centreId === centreId &&
        current.centreVersion === currentCentreVersion
          ? current.form
          : emptyForm()),
        [key]: value,
      },
      dateTouched:
        current.centreId === centreId &&
        current.centreVersion === currentCentreVersion &&
        current.dateTouched,
    }));
  };

  const setAttendanceDateTouched = () => {
    formRevisionRef.current += 1;
    setFormState((current) => ({
      centreId,
      centreVersion: currentCentreVersion,
      form:
        current.centreId === centreId &&
        current.centreVersion === currentCentreVersion
          ? current.form
          : emptyForm(),
      dateTouched: true,
    }));
  };

  const canRecord = hasAnyCount(form);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!centreId) {
      feedback.error("No centre selected");
      return;
    }
    if (attendanceDate > today) {
      feedback.error("Attendance date cannot be in the future");
      return;
    }
    if (!hasAnyCount(form)) {
      feedback.error(
        "Enter at least one non-zero headcount before recording attendance",
      );
      return;
    }
    const submittedCentreId = centreId;
    const submittedCentreVersion = currentCentreVersion;
    const submittedFormRevision = formRevisionRef.current;
    create.mutate(
      {
        centre_id: centreId,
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
          feedback.success("Attendance recorded");
          setFormState((current) =>
            current.centreId === submittedCentreId &&
            current.centreVersion === submittedCentreVersion &&
            formRevisionRef.current === submittedFormRevision
              ? {
                  centreId: submittedCentreId,
                  centreVersion: submittedCentreVersion,
                  form: emptyForm(),
                  dateTouched: false,
                }
              : current,
          );
        },
        onError: (error: unknown) =>
          feedback.errorFrom(error, {
            title: "Could not record attendance",
            description: "Try again.",
          }),
      },
    );
  };

  const items = data?.items ?? [];
  const latestEntry = page === 0 ? items[0] : undefined;
  const visibleAttendanceTotal = Math.min(
    data?.total ?? 0,
    MAX_ATTENDANCE_ITEMS,
  );

  const [downloading, setDownloading] = React.useState(false);
  async function handleDownloadCsv() {
    if (exportFrom && exportTo && exportFrom > exportTo) {
      feedback.error("Export start date must not be after end date");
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
      const detail = await exportErrorDetail(error);
      if (detail) {
        feedback.error({
          title: "Could not download CSV",
          description: detail,
        });
      } else {
        const normalized = normalizeApiError(error, {
          title: "Could not download CSV",
          description: "Try again.",
        });
        feedback.error({
          title: normalized.title,
          description: normalized.description,
        });
      }
    } finally {
      setDownloading(false);
    }
  }

  return (
    <div className="page fade-in attendance-page field-sheet">
      <div className="attendance-titlebar">
        <div>
          <h1>Sangat Attendance</h1>
          <p>Centre-wide headcounts for each satsang date.</p>
        </div>
        <div className="attendance-title-meta">
          <span>Centre</span>
          <strong>{centre?.name ?? "No centre selected"}</strong>
          <span>
            {latestEntry
              ? `Last entry ${formatDisplayDate(latestEntry.attendance_date)}`
              : page > 0
                ? "Older entries"
                : "No entries recorded"}
          </span>
        </div>
      </div>

      <div className="attendance-tools">
        <p>
          Record one count after each satsang. Edit history when figures change.
        </p>
        <Can permission="sangat_attendance.export" centreId={centreId}>
          <div className="attendance-export">
            <Field label="Export from">
              <input
                type="date"
                className="attendance-tool-input"
                style={{ ...inputStyle, width: 150 }}
                value={exportFrom}
                onChange={(e) => setExportFrom(e.target.value)}
                max={today}
              />
            </Field>
            <Field label="Export to">
              <input
                type="date"
                className="attendance-tool-input"
                style={{ ...inputStyle, width: 150 }}
                value={exportTo}
                onChange={(e) => setExportTo(e.target.value)}
                max={today}
              />
            </Field>
            <SimsActionButton
              className="btn btn-ghost"
              onClick={handleDownloadCsv}
              disabled={downloading}
            >
              <Icon name="download" />
              {downloading ? "Downloading…" : "Download CSV"}
            </SimsActionButton>
          </div>
        </Can>
      </div>

      <form onSubmit={submit} className="attendance-entry">
        <div className="attendance-entry-head">
          <div>
            <h2>Record attendance</h2>
            <p>Enter totals from this centre&apos;s count sheet.</p>
          </div>
          <Field label="Date">
            <input
              type="date"
              className="attendance-date-input"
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
        </div>
        <div className="attendance-count-groups">
          <fieldset className="attendance-count-group">
            <legend>Adults</legend>
            {HALL_FIELDS.slice(0, 2).map((key) => (
              <Field key={key} label={FIELD_LABELS[key]}>
                <input
                  type="number"
                  min={0}
                  inputMode="numeric"
                  style={{ ...inputStyle, width: "100%" }}
                  value={form[key]}
                  onChange={(e) => set(key, e.target.value)}
                />
              </Field>
            ))}
          </fieldset>
          <fieldset className="attendance-count-group">
            <legend>Children</legend>
            {HALL_FIELDS.slice(2).map((key) => (
              <Field key={key} label={FIELD_LABELS[key]}>
                <input
                  type="number"
                  min={0}
                  inputMode="numeric"
                  style={{ ...inputStyle, width: "100%" }}
                  value={form[key]}
                  onChange={(e) => set(key, e.target.value)}
                />
              </Field>
            ))}
          </fieldset>
          <fieldset className="attendance-count-group">
            <legend>Transport</legend>
            {TRANSPORT_FIELDS.map((key) => (
              <Field key={key} label={FIELD_LABELS[key]}>
                <input
                  type="number"
                  min={0}
                  inputMode="numeric"
                  style={{ ...inputStyle, width: "100%" }}
                  value={form[key]}
                  onChange={(e) => set(key, e.target.value)}
                />
              </Field>
            ))}
          </fieldset>
        </div>
        <div className="attendance-comments">
          <Field label="Comments">
            <textarea
              rows={2}
              style={{ ...inputStyle, width: "100%", resize: "vertical" }}
              value={form.comments}
              onChange={(e) => set("comments", e.target.value)}
              maxLength={250}
            />
          </Field>
        </div>
        <div className="attendance-entry-foot">
          <p>
            {canRecord
              ? "Saved against the selected centre and date."
              : "Enter at least one non-zero headcount to enable recording."}
          </p>
          <SimsActionButton
            className="btn btn-primary"
            type="submit"
            disabled={create.isPending || !canRecord}
            title={
              canRecord
                ? undefined
                : "Enter at least one non-zero headcount first"
            }
          >
            {create.isPending ? "Saving…" : "Record attendance"}
          </SimsActionButton>
        </div>
      </form>

      <section className="attendance-history">
        <div className="attendance-history-head">
          <div>
            <h2>Recorded counts</h2>
            <p>Previous entries for {centre?.name ?? "this centre"}.</p>
          </div>
          <span>{(data?.total ?? 0).toLocaleString()} entries</span>
        </div>
        <div
          className="attendance-table-wrap"
          role="region"
          aria-label="Recorded attendance table"
          tabIndex={0}
        >
          <SimsRecordsTable className="tbl attendance-table">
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
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {isLoading && (
                <tr>
                  <td colSpan={12} className="attendance-empty">
                    Loading…
                  </td>
                </tr>
              )}
              {!isLoading && items.length === 0 && (
                <tr>
                  <td colSpan={12} className="attendance-empty">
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
                      <div className="row" style={{ gap: 6 }}>
                        <SimsActionButton
                          className="btn btn-ghost"
                          type="button"
                          onClick={() => setEditingId(r.id)}
                        >
                          Edit
                        </SimsActionButton>
                        <Can
                          permission="sangat_attendance.delete"
                          centreId={r.centre_id}
                        >
                          <SimsActionButton
                            className="btn btn-ghost"
                            type="button"
                            onClick={() => setRemoveTarget(r)}
                            disabled={remove.isPending}
                          >
                            Delete
                          </SimsActionButton>
                        </Can>
                      </div>
                    </td>
                  </tr>
                ),
              )}
            </tbody>
          </SimsRecordsTable>
        </div>
      </section>
      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={visibleAttendanceTotal}
        isFetching={isFetching}
        onPage={(nextPage) => {
          setEditingId(null);
          setPageState({
            centreId: scopeKey,
            centreVersion: currentCentreVersion,
            page: nextPage,
          });
        }}
        style={{ marginTop: 12 }}
      />
      {(data?.total ?? 0) > MAX_ATTENDANCE_ITEMS && (
        <p className="attendance-limit-note">
          Browse is limited to the most recent{" "}
          {MAX_ATTENDANCE_ITEMS.toLocaleString()} entries. Use the CSV date
          range for older records.
        </p>
      )}
      <ConfirmDialog
        open={removeTarget !== null}
        onOpenChange={(open) => {
          if (!open) setRemoveTarget(null);
        }}
        title="Delete this attendance record?"
        description={
          removeTarget
            ? `Remove the headcount recorded for ${formatDisplayDate(removeTarget.attendance_date) ?? removeTarget.attendance_date}.`
            : ""
        }
        consequences={[
          "This permanently deletes the entry and cannot be undone.",
        ]}
        confirmLabel="Delete record"
        destructive
        pending={remove.isPending}
        onConfirm={async () => {
          if (!removeTarget) return;
          try {
            await remove.mutateAsync(removeTarget.id);
            feedback.success("Attendance record deleted");
            if (editingId === removeTarget.id) setEditingId(null);
            setRemoveTarget(null);
          } catch (error: unknown) {
            throw normalizeApiError(error, {
              title: "Could not delete attendance",
              description: "Try again.",
            });
          }
        }}
      />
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
  const mountedRef = React.useRef(true);
  const formRevisionRef = React.useRef(0);
  const update = useUpdateSangatAttendance(record.id);
  React.useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const set = (key: keyof FormState, value: string) => {
    formRevisionRef.current += 1;
    setForm((f) => ({ ...f, [key]: value }));
  };

  const canSave = hasAnyCount(form);

  const save = () => {
    if (!form.attendance_date) {
      feedback.error("Attendance date is required");
      return;
    }
    if (form.attendance_date > maxDate) {
      feedback.error("Attendance date cannot be in the future");
      return;
    }
    if (!canSave) {
      feedback.error("Enter at least one non-zero headcount before saving");
      return;
    }
    const submittedFormRevision = formRevisionRef.current;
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
          if (!mountedRef.current) return;
          feedback.success("Entry updated");
          if (formRevisionRef.current === submittedFormRevision) {
            onDone();
          }
        },
        onError: () => {
          if (mountedRef.current) feedback.error("Could not update entry");
        },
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
        <SimsActionButton
          className="btn btn-primary"
          type="button"
          onClick={save}
          disabled={update.isPending || !canSave}
          title={
            canSave ? undefined : "Enter at least one non-zero headcount first"
          }
        >
          Save
        </SimsActionButton>
        <SimsActionButton
          className="btn btn-ghost"
          type="button"
          onClick={onDone}
        >
          Cancel
        </SimsActionButton>
      </td>
    </tr>
  );
}
