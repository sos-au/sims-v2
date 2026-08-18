"use client";

/**
 * Settings → Document types.
 *
 * Admin-managed catalog of the documents a sevadar can have on file (e.g.
 * "Working With Children Check"). Marking a type "required" drives the
 * missing-required-documents indicator on each sevadar's Documents tab.
 * Gated by the `document_type.manage` permission.
 */
import * as React from "react";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  useCreateDocumentType,
  useDocumentTypes,
  useUpdateDocumentType,
} from "@/lib/sevadar-documents-api";

const inputStyle: React.CSSProperties = {
  height: 34,
  padding: "0 10px",
  borderRadius: 9,
  border: "1px solid var(--line)",
  background: "var(--surface)",
  fontSize: 13,
  color: "var(--ink)",
};

export default function DocumentTypesPage() {
  const { can, isLoading: meLoading } = useCurrentUser();
  const { centreId } = useCentre();
  const { data: types = [], isLoading } = useDocumentTypes(centreId, true);
  const create = useCreateDocumentType();
  const [name, setName] = React.useState("");
  const [code, setCode] = React.useState("");
  const [isRequired, setIsRequired] = React.useState(false);
  const [requiresExpiry, setRequiresExpiry] = React.useState(false);

  if (meLoading) return null;

  if (!can("document_type.manage")) {
    return (
      <div
        className="card card-pad"
        style={{ maxWidth: 520, margin: "40px auto", textAlign: "center" }}
      >
        <Icon
          name="settings"
          style={{ width: 28, height: 28, color: "var(--ink-faint)" }}
        />
        <h1 style={{ fontSize: 18, fontWeight: 800, marginTop: 10 }}>
          Not authorized
        </h1>
        <p className="faint" style={{ marginTop: 6 }}>
          You need the <code>document_type.manage</code> permission to manage
          document types.
        </p>
      </div>
    );
  }

  function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim() || !centreId) return;
    create.mutate(
      {
        centre_id: centreId,
        name: name.trim(),
        code: code.trim() || null,
        is_required: isRequired,
        requires_expiry: requiresExpiry,
        allows_multiple: false,
      },
      {
        onSuccess: () => {
          toast.success("Document type added");
          setName("");
          setCode("");
          setIsRequired(false);
          setRequiresExpiry(false);
        },
        onError: (err: unknown) => {
          const detail = (err as { response?: { data?: { detail?: string } } })
            ?.response?.data?.detail;
          toast.error(detail || "Could not add document type");
        },
      },
    );
  }

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">Settings</div>
          <h1 className="title">Document types</h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            What documents sevadars can upload, and which ones are required
          </p>
        </div>
      </div>

      <form
        onSubmit={handleCreate}
        className="card card-pad"
        style={{ marginBottom: 18 }}
      >
        <div
          className="row"
          style={{ gap: 10, flexWrap: "wrap", alignItems: "center" }}
        >
          <input
            type="text"
            placeholder="e.g. Working With Children Check"
            style={{ ...inputStyle, width: 280 }}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <input
            type="text"
            placeholder="Code (optional)"
            style={{ ...inputStyle, width: 140 }}
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
          <label className="row" style={{ gap: 6, fontSize: 13 }}>
            <input
              type="checkbox"
              checked={isRequired}
              onChange={(e) => setIsRequired(e.target.checked)}
            />
            Required
          </label>
          <label className="row" style={{ gap: 6, fontSize: 13 }}>
            <input
              type="checkbox"
              checked={requiresExpiry}
              onChange={(e) => setRequiresExpiry(e.target.checked)}
            />
            Requires expiry
          </label>
          <button
            className="btn btn-primary"
            type="submit"
            disabled={create.isPending}
          >
            {create.isPending ? "Adding…" : "Add type"}
          </button>
        </div>
      </form>

      <div className="card" style={{ overflowX: "auto" }}>
        <table className="tbl">
          <thead>
            <tr>
              <th>Name</th>
              <th>Code</th>
              <th>Required</th>
              <th>Expiry</th>
              <th>Active</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={6} className="faint" style={{ padding: 16 }}>
                  Loading…
                </td>
              </tr>
            )}
            {!isLoading && types.length === 0 && (
              <tr>
                <td colSpan={6} className="faint" style={{ padding: 16 }}>
                  No document types yet.
                </td>
              </tr>
            )}
            {types.map((t) => (
              <DocumentTypeRow key={t.id} type={t} />
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function DocumentTypeRow({
  type,
}: {
  type: {
    id: string;
    name: string;
    code?: string | null;
    is_required: boolean;
    requires_expiry?: boolean;
    is_active: boolean;
  };
}) {
  const update = useUpdateDocumentType(type.id);

  function toggleRequired() {
    update.mutate(
      { is_required: !type.is_required },
      { onError: () => toast.error("Could not update") },
    );
  }

  function toggleExpiry() {
    update.mutate(
      { requires_expiry: !type.requires_expiry },
      { onError: () => toast.error("Could not update") },
    );
  }

  function toggleActive() {
    update.mutate(
      { is_active: !type.is_active },
      {
        onSuccess: () =>
          toast.success(type.is_active ? "Deactivated" : "Reactivated"),
        onError: () => toast.error("Could not update"),
      },
    );
  }

  return (
    <tr>
      <td style={{ fontWeight: 600 }}>{type.name}</td>
      <td className="faint" style={{ fontFamily: "monospace", fontSize: 12 }}>
        {type.code || "—"}
      </td>
      <td>
        <button
          className="btn btn-ghost btn-sm"
          onClick={toggleRequired}
          disabled={update.isPending}
        >
          {type.is_required ? "Required" : "Optional"}
        </button>
      </td>
      <td>
        <button
          className="btn btn-ghost btn-sm"
          onClick={toggleExpiry}
          disabled={update.isPending}
        >
          {type.requires_expiry ? "Expiry on" : "Expiry off"}
        </button>
      </td>
      <td>
        <span
          className={type.is_active ? "faint" : "faint"}
          style={{
            color: type.is_active ? "var(--ok, green)" : "var(--ink-faint)",
          }}
        >
          {type.is_active ? "Active" : "Inactive"}
        </span>
      </td>
      <td>
        <button
          className="btn btn-ghost btn-sm"
          onClick={toggleActive}
          disabled={update.isPending}
        >
          {type.is_active ? "Deactivate" : "Reactivate"}
        </button>
      </td>
    </tr>
  );
}
