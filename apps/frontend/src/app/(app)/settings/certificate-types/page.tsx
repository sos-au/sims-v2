"use client";

/**
 * Settings → Certificate types.
 *
 * Admin-managed catalog of certificates/licenses a sevadar can hold (e.g.
 * "Working With Children Certificate"). Each type controls whether recording
 * it on a sevadar requires an ID/license number and/or an expiry date, and
 * whether it should be flagged on seva reports. Gated by the
 * `certificate_type.manage` permission.
 */
import * as React from "react";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import {
  useCertificateTypes,
  useCreateCertificateType,
  useUpdateCertificateType,
} from "@/lib/certificate-types-api";

const inputStyle: React.CSSProperties = {
  height: 34,
  padding: "0 10px",
  borderRadius: 9,
  border: "1px solid var(--line)",
  background: "var(--surface)",
  fontSize: 13,
  color: "var(--ink)",
};

export default function CertificateTypesPage() {
  const { can, isLoading: meLoading } = useCurrentUser();
  const { centreId } = useCentre();
  const { data: types = [], isLoading } = useCertificateTypes(centreId, true);
  const create = useCreateCertificateType();
  const [name, setName] = React.useState("");
  const [code, setCode] = React.useState("");
  const [requiresIdNumber, setRequiresIdNumber] = React.useState(false);
  const [requiresExpiry, setRequiresExpiry] = React.useState(false);
  const [showOnReport, setShowOnReport] = React.useState(false);

  if (meLoading) return null;

  if (!can("certificate_type.manage")) {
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
          You need the <code>certificate_type.manage</code> permission to manage
          certificate types.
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
        code: code.trim() ? code.trim().toUpperCase() : null,
        requires_id_number: requiresIdNumber,
        requires_expiry: requiresExpiry,
        show_on_report: showOnReport,
      },
      {
        onSuccess: () => {
          toast.success("Certificate type added");
          setName("");
          setCode("");
          setRequiresIdNumber(false);
          setRequiresExpiry(false);
          setShowOnReport(false);
        },
        onError: (err: unknown) => {
          const detail = (err as { response?: { data?: { detail?: string } } })
            ?.response?.data?.detail;
          toast.error(detail || "Could not add certificate type");
        },
      },
    );
  }

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">Settings</div>
          <h1 className="title">Certificate types</h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            What certificates & licenses sevadars can hold, and what each one
            requires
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
            placeholder="e.g. Working With Children Certificate"
            style={{ ...inputStyle, width: 280 }}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <input
            type="text"
            placeholder="Code (e.g. WWCC)"
            style={{ ...inputStyle, width: 140 }}
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
          <label className="row" style={{ gap: 6, fontSize: 13 }}>
            <input
              type="checkbox"
              checked={requiresIdNumber}
              onChange={(e) => setRequiresIdNumber(e.target.checked)}
            />
            Requires ID number
          </label>
          <label className="row" style={{ gap: 6, fontSize: 13 }}>
            <input
              type="checkbox"
              checked={requiresExpiry}
              onChange={(e) => setRequiresExpiry(e.target.checked)}
            />
            Requires expiry date
          </label>
          <label className="row" style={{ gap: 6, fontSize: 13 }}>
            <input
              type="checkbox"
              checked={showOnReport}
              onChange={(e) => setShowOnReport(e.target.checked)}
            />
            Show on seva report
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
              <th>ID number</th>
              <th>Expiry date</th>
              <th>Seva report</th>
              <th>Active</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {isLoading && (
              <tr>
                <td colSpan={7} className="faint" style={{ padding: 16 }}>
                  Loading…
                </td>
              </tr>
            )}
            {!isLoading && types.length === 0 && (
              <tr>
                <td colSpan={7} className="faint" style={{ padding: 16 }}>
                  No certificate types yet.
                </td>
              </tr>
            )}
            {types.map((t) => (
              <CertificateTypeRow key={t.id} type={t} />
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function CertificateTypeRow({
  type,
}: {
  type: {
    id: string;
    name: string;
    code?: string | null;
    requires_id_number: boolean;
    requires_expiry: boolean;
    show_on_report: boolean;
    is_active: boolean;
  };
}) {
  const update = useUpdateCertificateType(type.id);

  function toggle(
    field: "requires_id_number" | "requires_expiry" | "show_on_report",
  ) {
    update.mutate(
      { [field]: !type[field] },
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
      <td>
        <code style={{ fontSize: 12 }}>{type.code ?? "—"}</code>
      </td>
      <td>
        <button
          className="btn btn-ghost btn-sm"
          onClick={() => toggle("requires_id_number")}
          disabled={update.isPending}
        >
          {type.requires_id_number ? "Required" : "Optional"}
        </button>
      </td>
      <td>
        <button
          className="btn btn-ghost btn-sm"
          onClick={() => toggle("requires_expiry")}
          disabled={update.isPending}
        >
          {type.requires_expiry ? "Required" : "Optional"}
        </button>
      </td>
      <td>
        <button
          className="btn btn-ghost btn-sm"
          onClick={() => toggle("show_on_report")}
          disabled={update.isPending}
        >
          {type.show_on_report ? "Shown" : "Hidden"}
        </button>
      </td>
      <td>
        <span
          className="faint"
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
