"use client";

import * as React from "react";
import { Upload } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { InlineFeedback } from "@/components/feedback/inline-feedback";
import { normalizeApiError } from "@/lib/api-error";
import { useCreateAttendanceImport } from "@/lib/attendance-intake-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { type UploadSummary, uploadSummaryText } from "./import-copy";

const CSV_TEMPLATE = [
  "ID,first name,last name,phone number,center location,checkin time,checkout time,email address,vaccination status,visitor status,company name,signed declaration",
  "001,Alex,Sample,0491 570 006,Example Centre,01/01/2025 09:00,01/01/2025 09:30,,Unspecified,SEVADAR,Example Company,TRUE",
].join("\n");

const NO_ANSWER =
  "The server did not answer. Check the connection, then upload the file again.";

type Props = {
  centreId: string;
  /** Receives the result sentence, so the page can keep it on screen. */
  onUploaded: (sentence: string) => void;
};

function downloadTemplate() {
  const blob = new Blob([CSV_TEMPLATE], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "attendance-import-template.csv";
  link.click();
  URL.revokeObjectURL(url);
}

export function UploadDialog({ centreId, onUploaded }: Props) {
  const { canInCentre } = useCurrentUser();
  const [open, setOpen] = React.useState(false);
  if (!canInCentre("attendance_import.upload", centreId)) return null;
  return (
    <>
      <button
        type="button"
        className="btn btn-ghost import-upload-button"
        onClick={() => setOpen(true)}
      >
        <Upload aria-hidden="true" />
        Upload file
      </button>
      <Dialog open={open} onOpenChange={setOpen}>
        {open && (
          <UploadForm
            centreId={centreId}
            onUploaded={onUploaded}
            close={() => setOpen(false)}
          />
        )}
      </Dialog>
    </>
  );
}

type Problem = { title: string; description: string };

const NOT_UPLOADED = "The file was not uploaded";

function useUploadSubmit(
  centreId: string,
  onUploaded: (sentence: string) => void,
) {
  const upload = useCreateAttendanceImport();
  const [result, setResult] = React.useState<string | null>(null);
  const [problem, setProblem] = React.useState<Problem | null>(null);

  function send(file: File | null) {
    if (!file) {
      setProblem({
        title: NOT_UPLOADED,
        description: "No file was chosen. Choose a CSV file, then upload.",
      });
      return;
    }
    setProblem(null);
    upload.mutate(
      { centre_id: centreId, file },
      {
        onSuccess: (batch: { summary: UploadSummary }) => {
          const sentence = uploadSummaryText(batch.summary);
          setResult(sentence);
          onUploaded(sentence);
        },
        onError: (caught) =>
          setProblem({
            title: NOT_UPLOADED,
            description: normalizeApiError(caught, {
              title: NOT_UPLOADED,
              description: NO_ANSWER,
            }).description,
          }),
      },
    );
  }

  return { send, result, problem, setProblem, busy: upload.isPending };
}

function UploadFooter({
  done,
  busy,
  onClose,
  onSend,
}: {
  done: boolean;
  busy: boolean;
  onClose: () => void;
  onSend: () => void;
}) {
  if (done) {
    return (
      <DialogFooter className="task8-dialog-footer">
        <button type="button" className="btn btn-primary" onClick={onClose}>
          Close
        </button>
      </DialogFooter>
    );
  }
  return (
    <DialogFooter className="task8-dialog-footer">
      <button
        type="button"
        className="btn btn-ghost"
        disabled={busy}
        onClick={onClose}
      >
        Cancel
      </button>
      <button
        type="button"
        className="btn btn-primary"
        disabled={busy}
        onClick={onSend}
      >
        {busy ? "Uploading…" : "Upload"}
      </button>
    </DialogFooter>
  );
}

function UploadForm({
  centreId,
  onUploaded,
  close,
}: Props & { close: () => void }) {
  const fileId = React.useId();
  const [file, setFile] = React.useState<File | null>(null);
  const { send, result, problem, setProblem, busy } = useUploadSubmit(
    centreId,
    onUploaded,
  );

  return (
    <DialogContent
      className="task8-dialog import-dialog"
      showCloseButton={!busy}
    >
      <DialogHeader>
        <DialogTitle>Upload attendance file</DialogTitle>
        <DialogDescription>
          Choose the CSV export of the check-in system. Up to 10,000 rows and 25
          MiB.
        </DialogDescription>
      </DialogHeader>
      {result ? (
        <div className="task8-dialog-body">
          <InlineFeedback
            variant="success"
            title="The file is uploaded"
            description={result}
          />
        </div>
      ) : (
        <UploadFields
          fileId={fileId}
          file={file}
          busy={busy}
          problem={problem}
          onFile={(next) => {
            setFile(next);
            setProblem(null);
          }}
        />
      )}
      <UploadFooter
        done={!!result}
        busy={busy}
        onClose={close}
        onSend={() => send(file)}
      />
    </DialogContent>
  );
}

function UploadFields({
  fileId,
  file,
  busy,
  problem,
  onFile,
}: {
  fileId: string;
  file: File | null;
  busy: boolean;
  problem: Problem | null;
  onFile: (file: File | null) => void;
}) {
  return (
    <div className="task8-dialog-body">
      <label className="task8-field" htmlFor={fileId}>
        <span>Choose a CSV file</span>
        <input
          id={fileId}
          type="file"
          accept="text/csv,.csv"
          disabled={busy}
          onChange={(event) => onFile(event.target.files?.[0] ?? null)}
        />
      </label>
      <p className="task8-dialog-status">
        Required: ID, first name, last name, phone number and check-in time.
        Check-out is optional. Centre, email and other export columns are kept
        with each check-in.
      </p>
      <p className="task8-dialog-status">
        <button
          type="button"
          className="import-link-button"
          onClick={downloadTemplate}
        >
          Download CSV template
        </button>
      </p>
      {busy && (
        <p className="task8-dialog-status" role="status">
          Uploading {file?.name ?? "the file"}. SIMS checks every row and looks
          for matches, so a large file can take a minute.
        </p>
      )}
      {problem && (
        <InlineFeedback
          variant="error"
          title={problem.title}
          description={problem.description}
        />
      )}
    </div>
  );
}
