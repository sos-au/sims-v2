"use client";

import * as React from "react";
import { feedback } from "@/lib/feedback";
import { normalizeApiError } from "@/lib/api-error";
import { Badge, Field } from "@/components/primitives";
import { Can } from "@/components/can";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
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
import { formatDisplayDateTime, getTodayIsoDate } from "@/lib/utils";

const STATES: Array<IntakeState | "ALL"> = [
  "ALL",
  "RECEIVED",
  "INVALID",
  "SUGGESTIONS_READY",
  "UNMATCHED",
  "NEEDS_INFORMATION",
  "MATCHED",
  "TEMPORARY_SUBJECT",
  "PUBLISHED",
  "NOT_A_MATCH",
  "REJECTED",
  "SUPERSEDED",
  "WITHDRAWN",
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
  const { canInCentre } = useCurrentUser();
  const canWrite = canInCentre("attendance.import", centreId);
  const [state, setState] = React.useState<IntakeState | "ALL">(
    "SUGGESTIONS_READY",
  );
  const [selectedId, setSelectedId] = React.useState<string | null>(null);
  const [search, setSearch] = React.useState("");
  const [importFile, setImportFile] = React.useState<File | null>(null);
  const [temporaryEventId, setTemporaryEventId] = React.useState("");
  const [temporarySessionKey, setTemporarySessionKey] = React.useState("");
  const deferredSearch = React.useDeferredValue(search.trim());
  const [sourceRevision, setSourceRevision] = React.useState(() =>
    getTodayIsoDate(),
  );
  const {
    data: records = [],
    isLoading,
    hasNextPage,
    fetchNextPage,
    isFetchingNextPage,
  } = useAttendanceIntakeRecords(centreId, state, deferredSearch);
  const { data: temporarySubjects } = useTemporarySubjects(
    centreId ?? undefined,
  );
  const createImport = useCreateAttendanceImport();
  const decide = useDecideAttendanceRecord();
  const publish = usePublishAttendanceRecord();

  function clearAllFilters() {
    setSearch("");
    setState("SUGGESTIONS_READY");
    setSelectedId(null);
  }

  const effectiveSelectedId = records.some((record) => record.id === selectedId)
    ? selectedId
    : null;
  const selected =
    records.find((record) => record.id === effectiveSelectedId) ??
    records[0] ??
    null;
  const visibleRecords = records;

  function importCsv() {
    if (!centreId || !importFile) {
      feedback.error("Choose attendance CSV file first");
      return;
    }
    const body: CsvImportInput = {
      centre_id: centreId,
      source_revision: sourceRevision.trim(),
      file: importFile,
    };
    createImport.mutate(body, {
      onSuccess: () => feedback.success("CSV staged for review"),
      onError: (error) =>
        feedback.errorFrom(error, {
          title: "Could not stage CSV",
          description: "Try again.",
        }),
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
      | "MATCHED"
      | "TEMPORARY_SUBJECT"
      | "NEEDS_INFORMATION"
      | "NOT_A_MATCH"
      | "REJECTED"
      | "UNDO",
    candidate?: IntakeCandidate,
    reason?: string,
  ) {
    if (!selected) return;
    const trimmedReason = reason?.trim();
    if (
      (decision === "NOT_A_MATCH" || decision === "REJECTED") &&
      !trimmedReason
    ) {
      feedback.error("Enter a reason before closing this row");
      return;
    }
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
          trimmedReason ??
          (decision === "NEEDS_INFORMATION"
            ? "Needs operator information"
            : undefined),
      },
      {
        onSuccess: () => feedback.success("Decision saved"),
        onError: (error) =>
          feedback.errorFrom(error, {
            title: "Could not save decision",
            description: "The record may have changed. Refresh review.",
          }),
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
            disabled={
              !canWrite || !centreId || !importFile || createImport.isPending
            }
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
        <div className="import-stage-fields">
          <Field label="Temporary event ID">
            <input
              value={temporaryEventId}
              onChange={(event) => setTemporaryEventId(event.target.value)}
            />
          </Field>
          <Field label="Temporary session key">
            <input
              value={temporarySessionKey}
              onChange={(event) => setTemporarySessionKey(event.target.value)}
            />
          </Field>
        </div>
        <div className="import-support-list">
          {(temporarySubjects?.items ?? []).slice(0, 6).map((subject) => (
            <TemporarySubjectRow
              key={subject.id}
              centreId={centreId}
              subject={subject}
              eventId={temporaryEventId}
              sessionKey={temporarySessionKey}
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
              disabled={!canWrite}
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
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={clearAllFilters}
          >
            Clear All
          </button>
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
            {hasNextPage && (
              <div
                className="row"
                style={{
                  justifyContent: "space-between",
                  gap: 10,
                  flexWrap: "wrap",
                  padding: "12px 16px",
                }}
              >
                <button
                  className="btn btn-ghost"
                  type="button"
                  onClick={() => {
                    void fetchNextPage();
                  }}
                  disabled={isFetchingNextPage}
                >
                  {isFetchingNextPage ? "Loading more rows…" : "Load more rows"}
                </button>
                <span className="faint">
                  {records.length} rows loaded. Continue to reach older rows.
                </span>
              </div>
            )}
          </div>
          <div className="intake-review card-pad">
            {selected ? (
              <ReviewPanel
                key={selected.id}
                record={selected}
                onDecision={decideRecord}
                onPublish={() =>
                  publish.mutate(selected.id, {
                    onSuccess: () => feedback.success("Attendance published"),
                    onError: (error) =>
                      feedback.errorFrom(error, {
                        title: "Could not publish attendance",
                        description: "Try again.",
                      }),
                  })
                }
                publishing={publish.isPending}
                deciding={decide.isPending}
              />
            ) : (
              <span className="faint">Select row to review.</span>
            )}
          </div>
        </div>
      </section>

      <Can permission="attendance.import" centreId={centreId}>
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
  deciding,
}: {
  record: IntakeRecord;
  onDecision: (
    decision:
      | "MATCHED"
      | "TEMPORARY_SUBJECT"
      | "NEEDS_INFORMATION"
      | "NOT_A_MATCH"
      | "REJECTED"
      | "UNDO",
    candidate?: IntakeCandidate,
    reason?: string,
  ) => void;
  onPublish: () => void;
  publishing: boolean;
  deciding: boolean;
}) {
  const [notAMatchReason, setNotAMatchReason] = React.useState("");
  const [showNotAMatchReason, setShowNotAMatchReason] = React.useState(false);
  const [reasonDecision, setReasonDecision] = React.useState<
    "NOT_A_MATCH" | "REJECTED"
  >("NOT_A_MATCH");
  const isEditable = ["RECEIVED", "UNMATCHED", "SUGGESTIONS_READY"].includes(
    record.state,
  );
  const canReopen = [
    "MATCHED",
    "TEMPORARY_SUBJECT",
    "NEEDS_INFORMATION",
    "NOT_A_MATCH",
    "REJECTED",
  ].includes(record.state);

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
            ? (formatDisplayDateTime(record.event_time) ?? "Not supplied")
            : "Not supplied"}
        </span>
        <span>
          <strong>Check-out</strong>
          <br />
          {record.event_end_time
            ? (formatDisplayDateTime(record.event_end_time) ?? "Not supplied")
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
              <Can permission="attendance.import" centreId={record.centre_id}>
                {isEditable && (
                  <button
                    className="btn btn-ghost"
                    disabled={deciding}
                    onClick={() =>
                      onDecision(
                        candidate.target_kind === "TEMPORARY"
                          ? "TEMPORARY_SUBJECT"
                          : "MATCHED",
                        candidate,
                      )
                    }
                  >
                    {candidate.target_kind === "TEMPORARY"
                      ? "Use temporary"
                      : "Match"}
                  </button>
                )}
              </Can>
            </div>
          ))}
          {!record.candidates.length && (
            <span className="faint">No candidate meets threshold.</span>
          )}
        </div>
      </div>
      <Can permission="attendance.import" centreId={record.centre_id}>
        {isEditable && (
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            <button
              className="btn btn-primary"
              disabled={deciding}
              onClick={() => onDecision("TEMPORARY_SUBJECT")}
            >
              Create temporary subject
            </button>
            <button
              className="btn btn-ghost"
              disabled={deciding}
              onClick={() => onDecision("NEEDS_INFORMATION")}
            >
              Needs information
            </button>
            <button
              className="btn btn-ghost"
              type="button"
              disabled={deciding}
              onClick={() => {
                setReasonDecision("NOT_A_MATCH");
                setShowNotAMatchReason(true);
              }}
            >
              Not a match
            </button>
            <button
              className="btn btn-ghost"
              type="button"
              disabled={deciding}
              onClick={() => {
                setReasonDecision("REJECTED");
                setShowNotAMatchReason(true);
              }}
            >
              Reject row
            </button>
          </div>
        )}
        {canReopen && (
          <button
            className="btn btn-ghost"
            onClick={() =>
              onDecision("UNDO", undefined, "Reopened for further review")
            }
            disabled={deciding || publishing}
          >
            Reopen review
          </button>
        )}
        {(record.state === "MATCHED" ||
          record.state === "TEMPORARY_SUBJECT") && (
          <button
            className="btn btn-primary"
            onClick={onPublish}
            disabled={publishing || deciding}
          >
            {publishing ? "Publishing…" : "Publish attendance"}
          </button>
        )}
      </Can>
      {isEditable && showNotAMatchReason && (
        <Can permission="attendance.import" centreId={record.centre_id}>
          <div className="col" style={{ gap: 8, maxWidth: 560 }}>
            <label
              htmlFor="not-a-match-reason"
              style={{
                color: "var(--field-ink)",
                fontSize: 12.5,
                fontWeight: 700,
              }}
            >
              {reasonDecision === "REJECTED"
                ? "Reason for rejecting this row"
                : "Reason for not matching this row"}
            </label>
            <textarea
              id="not-a-match-reason"
              value={notAMatchReason}
              onChange={(event) => setNotAMatchReason(event.target.value)}
              maxLength={500}
              required
              aria-required="true"
              aria-describedby="not-a-match-reason-help"
              rows={3}
            />
            <span
              id="not-a-match-reason-help"
              className="faint"
              style={{ fontSize: 11.5 }}
            >
              Required. Explain why this row is not a match.{" "}
              {notAMatchReason.length}/500
            </span>
            <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
              <button
                className="btn btn-primary"
                type="button"
                onClick={() =>
                  onDecision(reasonDecision, undefined, notAMatchReason)
                }
                disabled={!notAMatchReason.trim() || deciding}
              >
                {deciding
                  ? "Saving…"
                  : reasonDecision === "REJECTED"
                    ? "Confirm rejection"
                    : "Confirm not a match"}
              </button>
              <button
                className="btn btn-ghost"
                type="button"
                onClick={() => {
                  setNotAMatchReason("");
                  setShowNotAMatchReason(false);
                  setReasonDecision("NOT_A_MATCH");
                }}
                disabled={deciding}
              >
                Cancel
              </button>
            </div>
          </div>
        </Can>
      )}
    </div>
  );
}

function TemporarySubjectRow({
  centreId,
  subject,
  eventId,
  sessionKey,
}: {
  centreId: string | null;
  eventId: string;
  sessionKey: string;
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
  const issueKeys = React.useRef(new Map<string, string>());
  const issueScope = `${subject.id}:${centreId ?? ""}:${eventId.trim()}:${sessionKey.trim()}`;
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
      <Can permission="attendance.import" centreId={centreId}>
        {!subject.active_card_code && (
          <button
            className="btn btn-ghost"
            disabled={issue.isPending || !eventId.trim() || !sessionKey.trim()}
            onClick={() => {
              if (!centreId) return;
              const idempotencyKey =
                issueKeys.current.get(issueScope) ?? crypto.randomUUID();
              issueKeys.current.set(issueScope, idempotencyKey);
              issue.mutate(
                {
                  centre_id: centreId,
                  event_id: eventId.trim(),
                  session_key: sessionKey.trim(),
                  idempotency_key: idempotencyKey,
                },
                {
                  onSuccess: (data) => {
                    issueKeys.current.delete(issueScope);
                    feedback.success(`Card ${data.display_code} issued`);
                  },
                  onError: (error) => {
                    const normalized = normalizeApiError(error, {
                      title: "Could not issue card",
                      description: "Try again.",
                    });
                    if (normalized.status === 409) {
                      issueKeys.current.delete(issueScope);
                    }
                    feedback.error({
                      title: normalized.title,
                      description: normalized.description,
                    });
                  },
                },
              );
            }}
          >
            Issue
          </button>
        )}
        {subject.active_card_assignment_id && (
          <button
            className="btn btn-ghost"
            disabled={transition.isPending}
            onClick={() =>
              centreId &&
              transition.mutate(
                {
                  assignmentId: subject.active_card_assignment_id!,
                  centreId,
                  transition: "RETURN",
                },
                {
                  onSuccess: () => feedback.success("Card returned"),
                  onError: (error) =>
                    feedback.errorFrom(error, {
                      title: "Could not return card",
                      description: "Try again.",
                    }),
                },
              )
            }
          >
            Return
          </button>
        )}
      </Can>
    </div>
  );
}
