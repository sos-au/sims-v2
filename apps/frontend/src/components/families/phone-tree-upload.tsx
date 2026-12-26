"use client";

import { ActionButton as SimsActionButton } from "@/components/ui/material-controls";
import * as React from "react";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { Can } from "@/components/can";
import { fileUrl } from "@/lib/api";
import {
  useDeleteFamilyPhoneTree,
  useUploadFamilyPhoneTree,
} from "@/lib/sangat-api";
import type { PhoneTreeFile } from "@/lib/api-types";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";

const ACCEPTED = ".pdf,.doc,.docx,.jpg,.jpeg,.png";

type PhoneTreeUploadProps = {
  familyId: string | null;
  /** Omitted on household-level surfaces, where no single person owns the
   *  form; the hooks then skip the per-person cache update. */
  sangatId?: string;
  centreId: string | null | undefined;
  current?: PhoneTreeFile | null;
  /** Stage file changes until the parent form saves. */
  deferSave?: boolean;
  pendingFile?: File | null;
  pendingRemoval?: boolean;
  onPendingFileChange?: (file: File | null) => void;
  onPendingRemovalChange?: (remove: boolean) => void;
};

export function PhoneTreeUpload({
  familyId,
  sangatId,
  centreId,
  current,
  deferSave = false,
  pendingFile = null,
  pendingRemoval = false,
  onPendingFileChange,
  onPendingRemovalChange,
}: PhoneTreeUploadProps) {
  const inputRef = React.useRef<HTMLInputElement>(null);
  const upload = useUploadFamilyPhoneTree(familyId, sangatId);
  const remove = useDeleteFamilyPhoneTree(familyId, sangatId);
  const [removeOpen, setRemoveOpen] = React.useState(false);

  const displayedCurrent =
    deferSave && (pendingFile || pendingRemoval) ? null : current;

  function selectFile(file: File | undefined) {
    if (!file) return;
    if (deferSave) {
      onPendingFileChange?.(file);
      onPendingRemovalChange?.(false);
      feedback.info("Phone-tree form staged — save to apply");
      return;
    }
    upload.mutate(file, {
      onSuccess: () => feedback.success("Phone-tree form uploaded"),
      onError: () => feedback.error("Could not upload phone-tree form"),
    });
  }

  function deleteFile() {
    if (deferSave) {
      if (pendingFile) {
        onPendingFileChange?.(null);
        return;
      }
      if (current) {
        onPendingRemovalChange?.(true);
        feedback.info("Phone-tree removal staged — save to apply");
      }
      return;
    }
    if (current) setRemoveOpen(true);
  }

  async function confirmDelete() {
    await remove.mutateAsync();
    feedback.success("Phone-tree form removed");
  }

  const statusLine = deferSave
    ? pendingFile
      ? `${pendingFile.name} · uploaded when you save`
      : pendingRemoval
        ? "Current form will be removed when you save"
        : current
          ? `${Math.ceil(current.size_bytes / 1024)} KB · protected household file`
          : "Optional. Uploaded when you save this person."
    : displayedCurrent
      ? `${Math.ceil(displayedCurrent.size_bytes / 1024)} KB · protected household file`
      : "Upload the current household phone-tree form.";

  const hasRemovableContent = deferSave
    ? Boolean(pendingFile || (current && !pendingRemoval))
    : Boolean(current);

  return (
    <div className="phone-tree-upload">
      <div className="phone-tree-file">
        <Icon name="file" style={{ width: 18, height: 18 }} />
        <div className="grow">
          {deferSave && pendingFile ? (
            <strong>{pendingFile.name}</strong>
          ) : deferSave && pendingRemoval ? (
            <strong>Phone-tree form pending removal</strong>
          ) : displayedCurrent ? (
            <a
              href={fileUrl(displayedCurrent.url)}
              target="_blank"
              rel="noreferrer"
            >
              {displayedCurrent.original_filename || "Phone-tree form"}
            </a>
          ) : (
            <strong>No phone-tree form uploaded</strong>
          )}
          <span>{statusLine}</span>
        </div>
      </div>
      <Can permission="sangat.write" centreId={centreId}>
        <div className="row phone-tree-actions" style={{ gap: 8 }}>
          <input
            ref={inputRef}
            type="file"
            accept={ACCEPTED}
            hidden
            aria-label="Upload household phone-tree form"
            onChange={(event) => {
              selectFile(event.target.files?.[0]);
              event.target.value = "";
            }}
          />
          <SimsActionButton
            type="button"
            className="btn btn-ghost btn-sm"
            disabled={
              deferSave
                ? false
                : !familyId || upload.isPending || remove.isPending
            }
            onClick={() => inputRef.current?.click()}
          >
            <Icon name="upload" style={{ width: 14, height: 14 }} />
            {upload.isPending
              ? "Uploading…"
              : (deferSave ? pendingFile : displayedCurrent)
                ? "Replace form"
                : "Choose form"}
          </SimsActionButton>
          {hasRemovableContent && (
            <SimsActionButton
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={!deferSave && (upload.isPending || remove.isPending)}
              onClick={deleteFile}
            >
              Remove
            </SimsActionButton>
          )}
        </div>
      </Can>
      {!deferSave && !familyId && (
        <span className="phone-tree-note">
          Assign a household before uploading.
        </span>
      )}
      {deferSave && !familyId && !pendingFile && !pendingRemoval && (
        <span className="phone-tree-note">
          Assign or stage a household before saving a phone-tree form.
        </span>
      )}
      {!deferSave && (
        <ConfirmDialog
          open={removeOpen}
          onOpenChange={setRemoveOpen}
          title="Remove phone-tree form?"
          description="The current household phone-tree form will be removed."
          confirmLabel="Remove form"
          destructive
          pending={remove.isPending}
          onConfirm={confirmDelete}
        />
      )}
    </div>
  );
}
