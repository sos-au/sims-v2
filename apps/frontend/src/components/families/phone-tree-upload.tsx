"use client";

import * as React from "react";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { Can } from "@/components/can";
import { fileUrl } from "@/lib/api";
import {
  useDeleteFamilyPhoneTree,
  useUploadFamilyPhoneTree,
} from "@/lib/sangat-api";
import type { PhoneTreeFile } from "@/lib/api-types";

const ACCEPTED = ".pdf,.doc,.docx,.jpg,.jpeg,.png";

export function PhoneTreeUpload({
  familyId,
  sangatId,
  centreId,
  current,
}: {
  familyId: string | null;
  sangatId: string;
  centreId: string | null | undefined;
  current?: PhoneTreeFile | null;
}) {
  const inputRef = React.useRef<HTMLInputElement>(null);
  const upload = useUploadFamilyPhoneTree(familyId, sangatId);
  const remove = useDeleteFamilyPhoneTree(familyId, sangatId);

  function selectFile(file: File | undefined) {
    if (!file) return;
    upload.mutate(file, {
      onSuccess: () => toast.success("Phone-tree form uploaded"),
      onError: () => toast.error("Could not upload phone-tree form"),
    });
  }

  function deleteFile() {
    if (!current || !confirm("Remove current phone-tree form?")) return;
    remove.mutate(undefined, {
      onSuccess: () => toast.success("Phone-tree form removed"),
      onError: () => toast.error("Could not remove phone-tree form"),
    });
  }

  return (
    <div className="phone-tree-upload">
      <div className="phone-tree-file">
        <Icon name="file" style={{ width: 18, height: 18 }} />
        <div className="grow">
          {current ? (
            <a href={fileUrl(current.url)} target="_blank" rel="noreferrer">
              {current.original_filename || "Phone-tree form"}
            </a>
          ) : (
            <strong>No phone-tree form uploaded</strong>
          )}
          <span>
            {current
              ? `${Math.ceil(current.size_bytes / 1024)} KB · protected household file`
              : "Upload the current household phone-tree form."}
          </span>
        </div>
      </div>
      <Can permission="sangat.write" centreId={centreId}>
        <div className="row phone-tree-actions" style={{ gap: 8 }}>
          <input
            ref={inputRef}
            type="file"
            accept={ACCEPTED}
            hidden
            onChange={(event) => {
              selectFile(event.target.files?.[0]);
              event.target.value = "";
            }}
          />
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            disabled={!familyId || upload.isPending || remove.isPending}
            onClick={() => inputRef.current?.click()}
          >
            <Icon name="upload" style={{ width: 14, height: 14 }} />
            {upload.isPending
              ? "Uploading…"
              : current
                ? "Replace form"
                : "Upload form"}
          </button>
          {current && (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={upload.isPending || remove.isPending}
              onClick={deleteFile}
            >
              Remove
            </button>
          )}
        </div>
      </Can>
      {!familyId && (
        <span className="phone-tree-note">
          Assign a household before uploading.
        </span>
      )}
    </div>
  );
}
