"use client";

import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import { useRef, useState } from "react";
import { Field, inputStyle } from "@/components/primitives";
import { normalizeApiError } from "@/lib/api-error";
import type { TourHost } from "@/lib/tour-allocation";
import {
  useConfirmTourContactMatches,
  useUploadTourContacts,
} from "@/lib/tour-allocation-api";
import { ContactMatchReview } from "./contact-match-review";
import { sourceLabel } from "./roster-review";
import styles from "./flow.module.css";

const maxFileBytes = 2 * 1024 * 1024;
const headers = "first_name,last_name,phone_number,location,id";

export function ContactImportPanel({
  host,
  sources,
}: {
  host: TourHost;
  sources: string[];
}) {
  const [opened, setOpened] = useState(false);
  return (
    <details
      className={`card card-pad ${styles.details}`}
      onToggle={(event) => {
        if (event.currentTarget.open) setOpened(true);
      }}
    >
      <summary>Import applicant contacts or review SIMS matches</summary>
      {opened && <ContactImportForm key={host} host={host} sources={sources} />}
    </details>
  );
}

function ContactImportForm({
  host,
  sources,
}: {
  host: TourHost;
  sources: string[];
}) {
  const upload = useUploadTourContacts(host);
  const confirm = useConfirmTourContactMatches(host);
  const fileInput = useRef<HTMLInputElement>(null);
  const [source, setSource] = useState(sources.length === 1 ? sources[0] : "");
  const [file, setFile] = useState<File | null>(null);
  const selected = sources.includes(source) ? source : "";
  const fileError = !file
    ? ""
    : !/\.(xlsx|csv)$/i.test(file.name)
      ? "Choose an .xlsx or .csv file."
      : file.size > maxFileBytes
        ? "The file is too large. The limit is 2 MiB."
        : "";
  const result = upload.data;
  const issues = result?.issues ?? [];
  function clearFile() {
    setFile(null);
    if (fileInput.current) fileInput.current.value = "";
  }
  if (!sources.length)
    return <p>No EOI source locations are configured for this tour.</p>;
  return (
    <div className={styles.importForm}>
      <p>
        Choose the location that collected the EOIs. Review contacts already
        imported there, or add names and phone numbers from a spreadsheet.
      </p>
      <Field label="Contact source location">
        <select
          value={selected}
          disabled={upload.isPending || confirm.isPending}
          required
          style={inputStyle}
          onChange={(event) => {
            setSource(event.target.value);
            clearFile();
            upload.reset();
            confirm.reset();
          }}
        >
          <option value="">Choose a location</option>
          {sources.map((slug) => (
            <option key={slug} value={slug}>
              {sourceLabel(slug)}
            </option>
          ))}
        </select>
      </Field>
      {selected && !upload.isPending && (
        <ContactMatchReview
          key={selected}
          host={host}
          location={selected}
          confirm={confirm}
        />
      )}
      <form
        className={styles.importForm}
        onSubmit={(event) => {
          event.preventDefault();
          if (
            selected &&
            file &&
            !fileError &&
            !upload.isPending &&
            !confirm.isPending
          ) {
            upload.mutate(
              { location: selected, file },
              { onSuccess: clearFile },
            );
          }
        }}
      >
        <h3>Import contacts</h3>
        <p>
          The import updates applicant contact details only. It does not link
          SIMS profiles, create people or change seva allocations.
        </p>
        <div className={styles.importFields}>
          <Field label="Contact spreadsheet">
            <input
              ref={fileInput}
              aria-required="true"
              disabled={!selected || upload.isPending || confirm.isPending}
              type="file"
              accept=".xlsx,.csv"
              onChange={(event) => {
                setFile(event.target.files?.[0] ?? null);
                upload.reset();
              }}
            />
          </Field>
        </div>
        <small>
          Excel (.xlsx) or CSV, up to 5,000 rows and 2 MiB. Use the columns{" "}
          <code>{headers.split(",").join(", ")}</code>. Use the EOI reference ID
          or, for a guest, the submission ID shown on their roster row. Format
          IDs and phone numbers as text to keep leading zeros.{" "}
          <a
            download="tour-eoi-contact-template.csv"
            href={`data:text/csv;charset=utf-8,${encodeURIComponent(headers + "\r\n")}`}
          >
            Download CSV template
          </a>
        </small>
        <SimsActionButton
          type="submit"
          className="btn btn-primary"
          disabled={
            !selected ||
            !file ||
            !!fileError ||
            upload.isPending ||
            confirm.isPending
          }
        >
          {upload.isPending ? "Importing contacts…" : "Import contacts"}
        </SimsActionButton>
        {fileError && <p role="alert">{fileError}</p>}
        {upload.isError && (
          <p role="alert">
            {
              normalizeApiError(upload.error, {
                title: "Contact import failed",
                description:
                  "Could not import contacts. Check the file and try again.",
              }).description
            }
          </p>
        )}
        {result && (
          <div>
            <p role="status">
              {sourceLabel(selected)}: {result.created} added, {result.updated}{" "}
              updated, {result.unchanged} unchanged, {result.skipped} skipped.
            </p>
            {issues.length > 0 && (
              <details>
                <summary>Review skipped rows</summary>
                <ul className={styles.importIssues}>
                  {issues.map((issue, i) => (
                    <li key={`${issue.row}-${i}`}>
                      Row {issue.row}: {issue.reason}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </div>
        )}
      </form>
    </div>
  );
}
