"use client";

import * as React from "react";
import { toast } from "sonner";
import { Badge, Field } from "@/components/primitives";
import { Can } from "@/components/can";
import { useCentre } from "@/components/centre-context";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  type CsvImportInput,
  type IntakeCandidate,
  type IntakeRecord,
  type IntakeState,
  useAttendanceIntakeRecords,
  useCreateAttendanceImport,
  useDecideAttendanceRecord,
  usePublishAttendanceRecord,
  useTransitionTemporaryCard,
} from "@/lib/attendance-intake-api";
import {
  useIssueTemporaryCard,
  useTemporarySubjects,
} from "@/lib/temporary-subjects-api";

const STATES: Array<IntakeState | "ALL"> = [
  "ALL",
  "SUGGESTIONS_READY",
  "UNMATCHED",
  "NEEDS_INFORMATION",
  "MATCHED",
  "TEMPORARY_SUBJECT",
  "PUBLISHED",
  "NOT_A_MATCH",
];

const CSV_TEMPLATE = [
  "ID,first name,last name,phone number,center location,checkin time,checkout time,email address,vaccination status,visitor status,company name,signed declaration",
  "001,Alex,Sample,0491 570 006,Example Centre,01/01/2025 09:00,01/01/2025 09:30,,Unspecified,SEVADAR,Example Company,TRUE",
].join("\n");

function stateLabel(state: string): string {
  return state.replaceAll("_", " ").toLowerCase();
}

function badgeKind(state: IntakeState): "gray" | "ok" | "warn" | "danger" {
  if (state === "PUBLISHED" || state === "MATCHED") return "ok";
  if (state === "INVALID" || state === "REJECTED" || state === "NOT_A_MATCH")
    return "danger";
  if (state === "NEEDS_INFORMATION" || state === "UNMATCHED") return "warn";
  return "gray";
}

function displayName(record: IntakeRecord): string {
  return (
    [record.raw_first_name, record.raw_last_name].filter(Boolean).join(" ") ||
    "Unnamed row"
  );
}

export default function AttendanceIntakePage() {
  const { centreId, centre } = useCentre();
  const [state, setState] = React.useState<IntakeState | "ALL">(
    "SUGGESTIONS_READY",
  );
  const [selectedId, setSelectedId] = React.useState<string | null>(null);
  const [search, setSearch] = React.useState("");
  const [importFile, setImportFile] = React.useState<File | null>(null);
  const [sourceRevision, setSourceRevision] = React.useState(() =>
    new Date().toISOString().slice(0, 10),
  );
  const { data: records = [], isLoading } = useAttendanceIntakeRecords(
    centreId,
    state,
  );
  const { data: temporarySubjects } = useTemporarySubjects(
    centreId ?? undefined,
  );
  const createImport = useCreateAttendanceImport();
  const decide = useDecideAttendanceRecord();
  const publish = usePublishAttendanceRecord();
  const selected =
    records.find((record) => record.id === selectedId) ?? records[0] ?? null;
  const visibleRecords = records.filter((record) =>
    `${displayName(record)} ${record.source_row_reference}`
      .toLowerCase()
      .includes(search.trim().toLowerCase()),
  );

  function importCsv() {
    if (!centreId || !importFile) {
      toast.error("Choose attendance CSV file first");
      return;
    }
    const body: CsvImportInput = {
      centre_id: centreId,
      source_revision: sourceRevision.trim(),
      file: importFile,
    };
    createImport.mutate(body, {
      onSuccess: () => toast.success("CSV staged for review"),
      onError: () => toast.error("Could not stage CSV"),
    });
  }

  function downloadTemplate() {
    const blob = new Blob([CSV_TEMPLATE], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "attendance-import-template.csv";
    link.click();
    URL.revokeObjectURL(url);
  }

  function decideRecord(
    decision:
      "MATCHED" | "TEMPORARY_SUBJECT" | "NEEDS_INFORMATION" | "NOT_A_MATCH",
    candidate?: IntakeCandidate,
  ) {
    if (!selected) return;
    decide.mutate(
      {
        recordId: selected.id,
        expectedRowVersion: selected.row_version,
        decision,
        targetKind:
          candidate?.target_kind ??
          (decision === "TEMPORARY_SUBJECT" ? "TEMPORARY" : undefined),
        targetId: candidate?.target_id,
        reason:
          decision === "NEEDS_INFORMATION"
            ? "Needs operator information"
            : undefined,
      },
      {
        onSuccess: () => toast.success("Decision saved"),
        onError: () =>
          toast.error("Record changed or decision failed. Refresh review."),
      },
    );
  }

  return (
    <div className="page fade-in field-sheet attendance-import-page">
      <div className="attendance-titlebar">
        <div>
          <h1>Attendance Import</h1>
          <p>
            Import source rows, review matches and publish trusted attendance.
          </p>
        </div>
        <div className="attendance-title-meta">
          <span>Centre</span>
          <strong>{centre?.name ?? "No centre selected"}</strong>
          <span>Source rows retained for audit</span>
        </div>
      </div>

      <div className="attendance-tools import-tools">
        <p>
          Use supplied CSV export. Check-out may be blank or absent; other
          source fields stay attached to the imported row.
        </p>
        <span className="import-limit">10,000 rows · 25 MiB maximum</span>
      </div>

      <section className="attendance-entry import-stage">
        <div className="attendance-entry-head">
          <div>
            <h2>Stage CSV file</h2>
            <p>Choose a file and identify its source revision before review.</p>
          </div>
        </div>
        <div className="import-stage-body">
          <div className="import-stage-fields">
            <Field label="Source revision">
              <input
                value={sourceRevision}
                onChange={(event) => setSourceRevision(event.target.value)}
              />
            </Field>
            <label className="btn btn-ghost import-file-button">
              {importFile ? importFile.name : "Choose CSV file"}
              <input
                type="file"
                accept="text/csv,.csv"
                aria-label="Attendance CSV file"
                hidden
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) setImportFile(file);
                }}
              />
            </label>
          </div>
          <p className="import-columns">
            Required: ID, first name, last name, phone number and check-in time.
            Check-out is optional. Centre, email and other export columns are
            retained when supplied.
          </p>
        </div>
        <div className="attendance-entry-foot import-stage-foot">
          <button
            className="btn btn-ghost"
            onClick={downloadTemplate}
            type="button"
          >
            Download CSV template
          </button>
          <button
            className="btn btn-primary"
            onClick={importCsv}
            disabled={!centreId || !importFile || createImport.isPending}
            style={{ marginTop: 12 }}
          >
            {createImport.isPending ? "Staging…" : "Stage CSV import"}
          </button>
        </div>
      </section>

      <section className="import-support">
        <div>
          <h2>Temporary cards</h2>
          <p>
            Provisional cards remain centre-scoped and can be returned or
            revoked.
          </p>
        </div>
        <div className="import-support-list">
          {(temporarySubjects?.items ?? []).slice(0, 6).map((subject) => (
            <TemporarySubjectRow
              key={subject.id}
              centreId={centreId}
              subject={subject}
            />
          ))}
          {!temporarySubjects?.items?.length && (
            <span className="faint">No temporary subjects.</span>
          )}
        </div>
      </section>

      <section className="attendance-history import-review">
        <div className="attendance-history-head">
          <div>
            <h2>Review imported rows</h2>
            <p>Resolve match suggestions before publishing attendance.</p>
          </div>
          <span className="import-count">{visibleRecords.length} rows</span>
        </div>
        <div className="import-review-toolbar">
          <div className="searchbar">
            <input
              aria-label="Search imported rows"
              placeholder="Search name or source row"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </div>
          <Select
            value={state}
            onValueChange={(value) => {
              if (value) setState(value as IntakeState | "ALL");
            }}
          >
            <SelectTrigger
              aria-label="Review state"
              className="import-status-trigger"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent
              align="start"
              alignItemWithTrigger={false}
              className="import-status-content"
              side="bottom"
            >
              {STATES.map((item) => (
                <SelectItem key={item} value={item}>
                  {item === "ALL" ? "All review states" : stateLabel(item)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="intake-layout">
          <div className="intake-list">
            {isLoading && (
              <div className="card-pad faint">Loading intake rows…</div>
            )}
            {!isLoading && visibleRecords.length === 0 && (
              <div className="card-pad faint">
                No rows in this review state.
              </div>
            )}
            {visibleRecords.map((record) => (
              <button
                key={record.id}
                className={`intake-row ${record.id === selected?.id ? "selected" : ""}`}
                onClick={() => setSelectedId(record.id)}
              >
                <span>
                  <strong>{displayName(record)}</strong>
                  <small>{record.source_row_reference}</small>
                </span>
                <Badge kind={badgeKind(record.state)}>
                  {stateLabel(record.state)}
                </Badge>
              </button>
            ))}
          </div>
          <div className="intake-review card-pad">
            {selected ? (
              <ReviewPanel
                record={selected}
                onDecision={decideRecord}
                onPublish={() =>
                  publish.mutate(selected.id, {
                    onSuccess: () => toast.success("Attendance published"),
                    onError: () => toast.error("Could not publish attendance"),
                  })
                }
                publishing={publish.isPending}
              />
            ) : (
              <span className="faint">Select row to review.</span>
            )}
          </div>
        </div>
      </section>

      <Can permission="attendance.write" centreId={centreId}>
        <p className="faint" style={{ marginTop: 10 }}>
          Decisions are durable, centre-scoped and version-checked.
        </p>
      </Can>
    </div>
  );
}

function ReviewPanel({
  record,
  onDecision,
  onPublish,
  publishing,
}: {
  record: IntakeRecord;
  onDecision: (
    decision:
      "MATCHED" | "TEMPORARY_SUBJECT" | "NEEDS_INFORMATION" | "NOT_A_MATCH",
    candidate?: IntakeCandidate,
  ) => void;
  onPublish: () => void;
  publishing: boolean;
}) {
  return (
    <div className="col" style={{ gap: 16 }}>
      <div className="row" style={{ justifyContent: "space-between", gap: 12 }}>
        <div>
          <h3 className="import-review-name">{displayName(record)}</h3>
        </div>
        <Badge kind={badgeKind(record.state)}>{stateLabel(record.state)}</Badge>
      </div>
      <div className="row" style={{ gap: 18, flexWrap: "wrap" }}>
        <span>
          <strong>Mobile</strong>
          <br />
          {record.raw_mobile || "Not supplied"}
        </span>
        <span>
          <strong>Email</strong>
          <br />
          {record.raw_email || "Not supplied"}
        </span>
        <span>
          <strong>Check-in</strong>
          <br />
          {record.event_time
            ? new Date(record.event_time).toLocaleString()
            : "Not supplied"}
        </span>
        <span>
          <strong>Check-out</strong>
          <br />
          {record.event_end_time
            ? new Date(record.event_end_time).toLocaleString()
            : "Not supplied"}
        </span>
      </div>
      {record.validation_warnings.map((warning) => (
        <div key={warning} className="notice notice-warn">
          {warning}
        </div>
      ))}
      <div>
        <h3 className="import-review-subheading">Candidate matches</h3>
        <div className="col" style={{ gap: 8, marginTop: 8 }}>
          {record.candidates.map((candidate) => (
            <div
              className="candidate-row"
              key={`${candidate.target_kind}-${candidate.target_id}`}
            >
              <span>
                <strong>{Math.round(candidate.score * 100)}%</strong>{" "}
                {candidate.target_kind.toLowerCase()}
                <small>{candidate.signals.join(" · ")}</small>
              </span>
              <button
                className="btn btn-ghost"
                onClick={() => onDecision("MATCHED", candidate)}
              >
                Match
              </button>
            </div>
          ))}
          {!record.candidates.length && (
            <span className="faint">No candidate meets threshold.</span>
          )}
        </div>
      </div>
      <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
        <button
          className="btn btn-primary"
          onClick={() => onDecision("TEMPORARY_SUBJECT")}
        >
          Create temporary subject
        </button>
        <button
          className="btn btn-ghost"
          onClick={() => onDecision("NEEDS_INFORMATION")}
        >
          Needs information
        </button>
        <button
          className="btn btn-ghost"
          onClick={() => onDecision("NOT_A_MATCH")}
        >
          Not a match
        </button>
        {(record.state === "MATCHED" ||
          record.state === "TEMPORARY_SUBJECT") && (
          <button
            className="btn btn-primary"
            onClick={onPublish}
            disabled={publishing}
          >
            {publishing ? "Publishing…" : "Publish attendance"}
          </button>
        )}
      </div>
    </div>
  );
}

function TemporarySubjectRow({
  centreId,
  subject,
}: {
  centreId: string | null;
  subject: {
    id: string;
    first_name?: string | null;
    last_name?: string | null;
    active_card_code?: string | null;
    active_card_assignment_id?: string | null;
  };
}) {
  const issue = useIssueTemporaryCard(subject.id);
  const transition = useTransitionTemporaryCard();
  const name =
    [subject.first_name, subject.last_name].filter(Boolean).join(" ") ||
    "Unnamed subject";
  return (
    <div className="candidate-row">
      <span>
        <strong>{name}</strong>
        <small>
          {subject.active_card_code
            ? `Card ${subject.active_card_code}`
            : "No card"}
        </small>
      </span>
      {!subject.active_card_code && (
        <button
          className="btn btn-ghost"
          onClick={() =>
            centreId &&
            issue.mutate(
              { centre_id: centreId, idempotency_key: crypto.randomUUID() },
              {
                onSuccess: (data) =>
                  toast.success(`Card ${data.display_code} issued`),
                onError: () => toast.error("Could not issue card"),
              },
            )
          }
        >
          Issue
        </button>
      )}
      {subject.active_card_assignment_id && (
        <button
          className="btn btn-ghost"
          onClick={() =>
            centreId &&
            transition.mutate(
              {
                assignmentId: subject.active_card_assignment_id!,
                centreId,
                transition: "RETURN",
              },
              {
                onSuccess: () => toast.success("Card returned"),
                onError: () => toast.error("Could not return card"),
              },
            )
          }
        >
          Return
        </button>
      )}
    </div>
  );
}
