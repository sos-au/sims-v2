"use client";

import * as React from "react";
import { toast } from "sonner";
import { Icon } from "@/components/icon";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import type { AustralianState } from "@/lib/api-types";
import {
  type ManagedSuburb,
  useCreateSuburb,
  useDeleteSuburb,
  useManagedSuburbs,
  useUpdateSuburb,
} from "@/lib/suburbs-api";

const STATES = [
  { value: "ACT", label: "Australian Capital Territory" },
  { value: "NSW", label: "New South Wales" },
  { value: "NT", label: "Northern Territory" },
  { value: "QLD", label: "Queensland" },
  { value: "SA", label: "South Australia" },
  { value: "TAS", label: "Tasmania" },
  { value: "VIC", label: "Victoria" },
  { value: "WA", label: "Western Australia" },
] as const satisfies readonly { value: AustralianState; label: string }[];

const inputStyle: React.CSSProperties = {
  height: 36,
  padding: "0 10px",
  borderRadius: 9,
  border: "1px solid var(--line-strong)",
  background: "var(--surface)",
  fontSize: 14,
  color: "var(--ink)",
};

function errorMessage(error: unknown, fallback: string): string {
  let detail: unknown;
  if (typeof error === "object" && error !== null && "response" in error) {
    const response = error.response;
    if (
      typeof response === "object" &&
      response !== null &&
      "data" in response
    ) {
      const data = response.data;
      if (typeof data === "object" && data !== null && "detail" in data) {
        detail = data.detail;
      }
    }
  }
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const message = detail.find(
      (item): item is { msg: string } =>
        typeof item === "object" &&
        item !== null &&
        "msg" in item &&
        typeof item.msg === "string",
    )?.msg;
    if (message) return message;
  }
  return fallback;
}

export default function SuburbsSettingsPage() {
  const { can, isLoading: meLoading } = useCurrentUser();
  const [filterState, setFilterState] = React.useState<AustralianState | "">(
    "",
  );
  const [name, setName] = React.useState("");
  const [state, setState] = React.useState<AustralianState>("VIC");
  const [postcode, setPostcode] = React.useState("");
  const suburbs = useManagedSuburbs(filterState);
  const create = useCreateSuburb();

  if (meLoading) return null;

  if (!can("suburb.manage")) {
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
          You need the <code>suburb.manage</code> permission to manage suburbs.
        </p>
      </div>
    );
  }

  function handleCreate(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedName = name.trim();
    if (!trimmedName) return;
    create.mutate(
      {
        name: trimmedName,
        state,
        postcode: postcode.trim() || null,
      },
      {
        onSuccess: () => {
          toast.success("Suburb added");
          setName("");
          setPostcode("");
        },
        onError: (error) =>
          toast.error(errorMessage(error, "Could not add suburb")),
      },
    );
  }

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">Settings</div>
          <h1 className="title">Suburbs</h1>
          <p
            className="faint"
            style={{ fontSize: 13, margin: "4px 0 0", maxWidth: 620 }}
          >
            Keep the canonical suburb list accurate. Member addresses use this
            list to derive their postcode automatically.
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
          style={{ gap: 12, flexWrap: "wrap", alignItems: "end" }}
        >
          <label style={{ display: "grid", gap: 5, minWidth: 220 }}>
            <span className="label">Suburb name</span>
            <input
              aria-label="Suburb name"
              type="text"
              placeholder="e.g. Carlton"
              style={inputStyle}
              value={name}
              onChange={(event) => setName(event.target.value)}
              maxLength={100}
            />
          </label>
          <label style={{ display: "grid", gap: 5, minWidth: 230 }}>
            <span className="label">State or territory</span>
            <select
              aria-label="State or territory"
              style={inputStyle}
              value={state}
              onChange={(event) =>
                setState(event.target.value as AustralianState)
              }
            >
              {STATES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.value} — {option.label}
                </option>
              ))}
            </select>
          </label>
          <label style={{ display: "grid", gap: 5, width: 130 }}>
            <span className="label">Postcode</span>
            <input
              aria-label="Postcode"
              type="text"
              inputMode="numeric"
              maxLength={4}
              pattern="[0-9]{4}"
              placeholder="Optional"
              style={inputStyle}
              value={postcode}
              onChange={(event) =>
                setPostcode(event.target.value.replace(/\D/g, ""))
              }
            />
          </label>
          <button
            className="btn btn-primary"
            type="submit"
            disabled={create.isPending || !name.trim()}
          >
            {create.isPending ? "Adding…" : "Add suburb"}
          </button>
        </div>
        <p className="faint" style={{ margin: "10px 0 0", fontSize: 12 }}>
          A suburb can appear once per state. Leave postcode blank only when the
          catalogue has no postcode for that suburb.
        </p>
      </form>

      <div className="card" style={{ overflowX: "auto" }}>
        <div
          className="row"
          style={{
            padding: "14px 16px",
            gap: 12,
            alignItems: "center",
            justifyContent: "space-between",
          }}
        >
          <div>
            <h2 style={{ fontSize: 16, fontWeight: 700, margin: 0 }}>
              Canonical list
            </h2>
            <p className="faint" style={{ margin: "3px 0 0", fontSize: 12 }}>
              Changes apply to new and updated household addresses.
            </p>
          </div>
          <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <span className="label">Filter</span>
            <select
              aria-label="Filter suburbs by state"
              style={{ ...inputStyle, minWidth: 170 }}
              value={filterState}
              onChange={(event) =>
                setFilterState(event.target.value as AustralianState | "")
              }
            >
              <option value="">All states</option>
              {STATES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.value}
                </option>
              ))}
            </select>
          </label>
        </div>
        {suburbs.isError ? (
          <div
            role="alert"
            className="section-empty"
            style={{ margin: "0 16px 16px" }}
          >
            <p>Could not load suburbs. Try again.</p>
            <button
              className="btn btn-ghost btn-sm"
              type="button"
              onClick={() => void suburbs.refetch()}
            >
              Retry
            </button>
          </div>
        ) : (
          <table className="tbl">
            <thead>
              <tr>
                <th>Suburb</th>
                <th>State</th>
                <th>Postcode</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {suburbs.isLoading && (
                <tr>
                  <td colSpan={4} className="faint" style={{ padding: 16 }}>
                    Loading canonical suburbs…
                  </td>
                </tr>
              )}
              {!suburbs.isLoading && suburbs.data?.length === 0 && (
                <tr>
                  <td colSpan={4} className="faint" style={{ padding: 16 }}>
                    No suburbs match this filter. Add the first canonical suburb
                    above.
                  </td>
                </tr>
              )}
              {suburbs.data?.map((suburb) => (
                <SuburbRow key={suburb.id} suburb={suburb} />
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

function SuburbRow({ suburb }: { suburb: ManagedSuburb }) {
  const [editing, setEditing] = React.useState(false);
  const [name, setName] = React.useState(suburb.name);
  const [postcode, setPostcode] = React.useState(suburb.postcode ?? "");
  const [confirmDelete, setConfirmDelete] = React.useState(false);
  const update = useUpdateSuburb(suburb.id);
  const remove = useDeleteSuburb();

  function save() {
    update.mutate(
      { name: name.trim(), postcode: postcode.trim() || null },
      {
        onSuccess: () => {
          toast.success("Suburb updated");
          setEditing(false);
        },
        onError: (error) =>
          toast.error(errorMessage(error, "Could not update suburb")),
      },
    );
  }

  function deleteSuburb() {
    remove.mutate(suburb.id, {
      onSuccess: () => toast.success("Suburb removed"),
      onError: (error) => {
        setConfirmDelete(false);
        toast.error(errorMessage(error, "Could not remove suburb"));
      },
    });
  }

  return (
    <tr>
      <td>
        {editing ? (
          <input
            aria-label={`Edit ${suburb.name} name`}
            type="text"
            style={{ ...inputStyle, minWidth: 180 }}
            value={name}
            onChange={(event) => setName(event.target.value)}
            maxLength={100}
          />
        ) : (
          <strong>{suburb.name}</strong>
        )}
      </td>
      <td>{suburb.state}</td>
      <td>
        {editing ? (
          <input
            aria-label={`Edit ${suburb.name} postcode`}
            type="text"
            inputMode="numeric"
            maxLength={4}
            pattern="[0-9]{4}"
            style={{ ...inputStyle, width: 100 }}
            value={postcode}
            onChange={(event) =>
              setPostcode(event.target.value.replace(/\D/g, ""))
            }
          />
        ) : (
          (suburb.postcode ?? <span className="faint">Not set</span>)
        )}
      </td>
      <td>
        <div className="row" style={{ gap: 6, justifyContent: "flex-end" }}>
          {editing ? (
            <>
              <button
                className="btn btn-primary btn-sm"
                type="button"
                onClick={save}
                disabled={update.isPending || !name.trim()}
              >
                {update.isPending ? "Saving…" : "Save"}
              </button>
              <button
                className="btn btn-ghost btn-sm"
                type="button"
                onClick={() => setEditing(false)}
              >
                Cancel
              </button>
            </>
          ) : confirmDelete ? (
            <>
              <button
                className="btn btn-danger btn-sm"
                type="button"
                onClick={deleteSuburb}
                disabled={remove.isPending}
              >
                {remove.isPending ? "Removing…" : "Confirm remove"}
              </button>
              <button
                className="btn btn-ghost btn-sm"
                type="button"
                onClick={() => setConfirmDelete(false)}
              >
                Keep
              </button>
            </>
          ) : (
            <>
              <button
                className="btn btn-ghost btn-sm"
                type="button"
                onClick={() => setEditing(true)}
              >
                Edit
              </button>
              <button
                className="btn btn-ghost btn-sm"
                type="button"
                onClick={() => setConfirmDelete(true)}
              >
                Remove
              </button>
            </>
          )}
        </div>
      </td>
    </tr>
  );
}
