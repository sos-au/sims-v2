"use client";

import * as React from "react";
import { toast } from "sonner";
import { Badge, Field, inputStyle } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import {
  useCreateCentre,
  useDeactivateCentre,
  useUpdateCentre,
} from "@/lib/centres-api";
import type {
  AustralianState,
  Centre,
  CentreClassification,
  CentreCreate,
  CentreHierarchyRole,
  CentreUpdate,
} from "@/lib/api-types";
import { useCurrentUser } from "@/lib/hooks/use-current-user";

const STATE_OPTIONS: AustralianState[] = [
  "NSW",
  "VIC",
  "WA",
  "SA",
  "QLD",
  "ACT",
  "TAS",
  "NT",
];

const STATE_TIMEZONES: Record<AustralianState, string> = {
  NSW: "Australia/Sydney",
  VIC: "Australia/Melbourne",
  WA: "Australia/Perth",
  SA: "Australia/Adelaide",
  QLD: "Australia/Brisbane",
  ACT: "Australia/Sydney",
  TAS: "Australia/Hobart",
  NT: "Australia/Darwin",
};

interface CentreDraft {
  name: string;
  code: string;
  classification: CentreClassification;
  hierarchyRole: CentreHierarchyRole;
  parentCentreId: string;
  catalogueSourceCentreId: string;
  state: AustralianState | "";
  timezone: string;
  streetAddress: string;
  suburb: string;
  postcode: string;
  notes: string;
}

const emptyDraft: CentreDraft = {
  name: "",
  code: "",
  classification: "SATSANG",
  hierarchyRole: "PARENT",
  parentCentreId: "",
  catalogueSourceCentreId: "",
  state: "",
  timezone: "Australia/Melbourne",
  streetAddress: "",
  suburb: "",
  postcode: "",
  notes: "",
};

function createDraft(canCreateParent: boolean): CentreDraft {
  return canCreateParent
    ? emptyDraft
    : { ...emptyDraft, hierarchyRole: "SATELLITE" };
}

function draftFromCentre(centre: Centre): CentreDraft {
  return {
    name: centre.name,
    code: centre.code,
    classification: centre.classification,
    hierarchyRole: centre.hierarchy_role ?? "PARENT",
    parentCentreId: centre.parent_centre_id ?? "",
    catalogueSourceCentreId: "",
    state: centre.state ?? "",
    timezone: centre.timezone,
    streetAddress: centre.street_address ?? "",
    suburb: centre.suburb ?? "",
    postcode: centre.postcode ?? "",
    notes: centre.notes ?? "",
  };
}

function errorDetail(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })
    ?.response?.data?.detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) =>
        typeof item === "string"
          ? item
          : typeof item === "object" &&
              item !== null &&
              "msg" in item &&
              typeof item.msg === "string"
            ? item.msg
            : null,
      )
      .filter(
        (item): item is string => item !== null && item.trim().length > 0,
      );
    if (messages.length > 0) return messages.join("; ");
  }
  return fallback;
}

function textOrNull(value: string): string | null {
  return value.trim() || null;
}

function parentCentres(
  centres: Centre[],
  excludeId: string | undefined,
  canWriteInCentre: (centreId: string) => boolean,
): Centre[] {
  return centres
    .filter(
      (centre) =>
        centre.id !== excludeId &&
        centre.is_active &&
        centre.classification === "SATSANG" &&
        centre.hierarchy_role === "PARENT" &&
        canWriteInCentre(centre.id),
    )
    .sort((a, b) => a.name.localeCompare(b.name));
}

function roleLabel(centre: Centre): string {
  if (centre.classification === "CONSTRUCTION_SITE") return "Construction site";
  return centre.hierarchy_role === "SATELLITE" ? "Satellite" : "Parent";
}

function badgeKind(centre: Centre): "indigo" | "warn" {
  return centre.classification === "CONSTRUCTION_SITE" ? "warn" : "indigo";
}

function buildCreateBody(draft: CentreDraft): CentreCreate {
  const isSatsang = draft.classification === "SATSANG";
  const hierarchyRole = isSatsang ? draft.hierarchyRole : null;
  return {
    name: draft.name.trim(),
    code: draft.code.trim(),
    classification: draft.classification,
    hierarchy_role: hierarchyRole,
    parent_centre_id:
      hierarchyRole === "SATELLITE" ? draft.parentCentreId || null : null,
    catalogue_source_centre_id:
      hierarchyRole === "PARENT" ? draft.catalogueSourceCentreId || null : null,
    state: draft.state || null,
    timezone: draft.timezone.trim() || "Australia/Melbourne",
    street_address: textOrNull(draft.streetAddress),
    suburb: textOrNull(draft.suburb),
    postcode: textOrNull(draft.postcode),
    notes: textOrNull(draft.notes),
  };
}

function buildUpdateBody(draft: CentreDraft): CentreUpdate {
  const isSatsang = draft.classification === "SATSANG";
  const hierarchyRole = isSatsang ? draft.hierarchyRole : null;
  return {
    name: draft.name.trim(),
    classification: draft.classification,
    hierarchy_role: hierarchyRole,
    parent_centre_id:
      hierarchyRole === "SATELLITE" ? draft.parentCentreId || null : null,
    state: draft.state || null,
    timezone: draft.timezone.trim() || "Australia/Melbourne",
    street_address: textOrNull(draft.streetAddress),
    suburb: textOrNull(draft.suburb),
    postcode: textOrNull(draft.postcode),
    notes: textOrNull(draft.notes),
  };
}

export default function CentresPage() {
  const {
    centres,
    isError: centresError,
    isLoading: centresLoading,
    refetch: refetchCentres,
  } = useCentre();
  const { can, canInCentre, isLoading: meLoading } = useCurrentUser();
  const canCreateParent = canInCentre("centre.write", null);
  const createCentre = useCreateCentre();
  const updateCentre = useUpdateCentre();
  const deactivateCentre = useDeactivateCentre();
  const [editingCentre, setEditingCentre] = React.useState<Centre | null>(null);
  const isEditing = editingCentre !== null;
  const [draft, setDraft] = React.useState<CentreDraft>(() =>
    createDraft(canCreateParent),
  );
  const [formError, setFormError] = React.useState<string | null>(null);

  const canRead = can("centre.read");
  const canWrite = can("centre.write");
  const canOpen = canRead || canWrite;
  const isSaving = createCentre.isPending || updateCentre.isPending;
  const sortedCentres = [...centres].sort((a, b) =>
    a.name.localeCompare(b.name),
  );
  const canWriteInCentre = (centreId: string) =>
    canInCentre("centre.write", centreId);
  const sourceOptions = parentCentres(
    centres,
    editingCentre?.id,
    canWriteInCentre,
  );
  const hasWritableCentres =
    canWrite && sortedCentres.some((centre) => canWriteInCentre(centre.id));

  if (meLoading || centresLoading) return null;

  if (!canOpen) {
    return (
      <div
        className="card card-pad"
        style={{ maxWidth: 560, margin: "40px auto" }}
      >
        <h1 className="title">Centres</h1>
        <p className="faint" style={{ marginTop: 8 }}>
          You need <code>centre.read</code> or <code>centre.write</code> to view
          centre settings.
        </p>
      </div>
    );
  }

  if (centresError) {
    return (
      <div
        className="card card-pad"
        style={{ maxWidth: 560, margin: "40px auto" }}
      >
        <h1 className="title">Centres</h1>
        <p role="alert" className="faint" style={{ marginTop: 8 }}>
          Could not load centres. Try again.
        </p>
        <button
          className="btn btn-primary"
          type="button"
          style={{ marginTop: 18 }}
          onClick={() => void refetchCentres()}
        >
          Retry
        </button>
      </div>
    );
  }

  function updateDraft<K extends keyof CentreDraft>(
    field: K,
    value: CentreDraft[K],
  ) {
    setDraft((current) => ({ ...current, [field]: value }));
    setFormError(null);
  }

  function startCreate() {
    setEditingCentre(null);
    setDraft(createDraft(canCreateParent));
    setFormError(null);
  }

  function startEditing(centre: Centre) {
    setEditingCentre(centre);
    setDraft(draftFromCentre(centre));
    setFormError(null);
  }

  function cancelEditing() {
    setEditingCentre(null);
    setDraft(createDraft(canCreateParent));
    setFormError(null);
  }

  function changeClassification(value: CentreClassification) {
    updateDraft("classification", value);
    if (value === "CONSTRUCTION_SITE") {
      setDraft((current) => ({
        ...current,
        classification: value,
        hierarchyRole: "PARENT",
        parentCentreId: "",
        catalogueSourceCentreId: "",
      }));
    }
  }

  function changeState(value: AustralianState | "") {
    setDraft((current) => ({
      ...current,
      state: value,
      timezone: value ? STATE_TIMEZONES[value] : current.timezone,
    }));
    setFormError(null);
  }

  function changeHierarchyRole(value: CentreHierarchyRole) {
    setDraft((current) => ({
      ...current,
      hierarchyRole: value,
      parentCentreId: value === "SATELLITE" ? current.parentCentreId : "",
      catalogueSourceCentreId:
        value === "PARENT" ? current.catalogueSourceCentreId : "",
    }));
    setFormError(null);
  }

  async function saveCentre(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft.name.trim() || !draft.code.trim()) {
      setFormError("Enter a centre name and code.");
      return;
    }
    if (
      draft.classification === "SATSANG" &&
      draft.hierarchyRole === "SATELLITE" &&
      !draft.parentCentreId
    ) {
      setFormError("Select an active parent centre for a satellite.");
      return;
    }
    if (
      !isEditing &&
      draft.classification === "SATSANG" &&
      draft.hierarchyRole === "PARENT" &&
      !draft.catalogueSourceCentreId
    ) {
      setFormError("Select a catalogue source for the new parent centre.");
      return;
    }

    try {
      if (editingCentre) {
        await updateCentre.mutateAsync({
          centreId: editingCentre.id,
          body: buildUpdateBody(draft),
        });
        toast.success("Centre updated");
      } else {
        await createCentre.mutateAsync(buildCreateBody(draft));
        toast.success("Centre created");
      }
      cancelEditing();
    } catch (error: unknown) {
      setFormError(errorDetail(error, "Could not save centre"));
    }
  }

  async function deactivate(centre: Centre) {
    if (!window.confirm(`Deactivate ${centre.name}?`)) return;
    const reason = window.prompt(
      "Reason for deactivation",
      "Centre deactivated",
    );
    if (reason === null) return;
    try {
      await deactivateCentre.mutateAsync({
        centreId: centre.id,
        reason: reason.trim() || "Centre deactivated",
      });
      toast.success("Centre deactivated");
    } catch (error: unknown) {
      toast.error(errorDetail(error, "Could not deactivate centre"));
    }
  }

  const parentName = (centre: Centre) =>
    centre.parent_centre_id
      ? (centres.find((item) => item.id === centre.parent_centre_id)?.name ??
        "Unknown parent")
      : null;

  return (
    <div className="page fade-in field-sheet field-sheet-list">
      <div className="page-head">
        <div>
          <div className="eyebrow">Admin</div>
          <h1 className="title">Centres</h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            Centre identity, lifecycle and parent catalogue ownership
          </p>
        </div>
        {canWrite && (
          <button
            className="btn btn-primary"
            type="button"
            onClick={startCreate}
          >
            Add centre
          </button>
        )}
      </div>

      {canWrite && (
        <form
          className="card card-pad field-sheet-form"
          onSubmit={saveCentre}
          aria-label={isEditing ? "Edit centre" : "Create centre"}
          style={{ maxWidth: "none", marginBottom: 18 }}
        >
          <div
            className="row"
            style={{ justifyContent: "space-between", gap: 12 }}
          >
            <div>
              <h2 className="sec">
                {isEditing ? "Edit centre" : "New centre"}
              </h2>
              <p className="faint" style={{ marginTop: 4 }}>
                Server validation remains authoritative for hierarchy changes.
              </p>
            </div>
            {isEditing && (
              <button
                className="btn btn-ghost"
                type="button"
                onClick={cancelEditing}
              >
                Cancel
              </button>
            )}
          </div>

          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))",
              gap: 14,
              marginTop: 18,
              alignItems: "end",
            }}
          >
            <Field label="Centre name">
              <input
                aria-label="Centre name"
                style={inputStyle}
                value={draft.name}
                required
                onChange={(event) => updateDraft("name", event.target.value)}
              />
            </Field>
            <Field
              label="Centre code"
              hint={
                isEditing
                  ? "Immutable after publication"
                  : "Unique operational code"
              }
            >
              <input
                aria-label="Centre code"
                style={inputStyle}
                value={draft.code}
                readOnly={isEditing}
                required
                onChange={(event) => updateDraft("code", event.target.value)}
              />
            </Field>
            <Field label="Classification">
              <select
                aria-label="Classification"
                style={inputStyle}
                value={draft.classification}
                disabled={isEditing}
                onChange={(event) =>
                  changeClassification(
                    event.target.value as CentreClassification,
                  )
                }
              >
                <option value="SATSANG">Satsang centre</option>
                {(canInCentre("centre.write", null) || isEditing) && (
                  <option value="CONSTRUCTION_SITE">Construction site</option>
                )}
              </select>
            </Field>
            {draft.classification === "SATSANG" && (
              <Field label="Hierarchy role">
                <select
                  aria-label="Hierarchy role"
                  style={inputStyle}
                  value={draft.hierarchyRole}
                  disabled={isEditing}
                  onChange={(event) =>
                    changeHierarchyRole(
                      event.target.value as CentreHierarchyRole,
                    )
                  }
                >
                  {(canCreateParent || isEditing) && (
                    <option value="PARENT">Parent centre</option>
                  )}
                  <option value="SATELLITE">Satellite centre</option>
                </select>
              </Field>
            )}
            {draft.classification === "SATSANG" &&
              draft.hierarchyRole === "SATELLITE" && (
                <Field label="Parent centre">
                  <select
                    aria-label="Parent centre"
                    style={inputStyle}
                    value={draft.parentCentreId}
                    onChange={(event) =>
                      updateDraft("parentCentreId", event.target.value)
                    }
                  >
                    <option value="">Select parent</option>
                    {sourceOptions.map((centre) => (
                      <option key={centre.id} value={centre.id}>
                        {centre.name} ({centre.code})
                      </option>
                    ))}
                  </select>
                </Field>
              )}
            {!isEditing &&
              draft.classification === "SATSANG" &&
              draft.hierarchyRole === "PARENT" && (
                <Field
                  label="Catalogue source"
                  hint="Copies the source parent's active catalogue"
                >
                  <select
                    aria-label="Catalogue source"
                    style={inputStyle}
                    value={draft.catalogueSourceCentreId}
                    onChange={(event) =>
                      updateDraft("catalogueSourceCentreId", event.target.value)
                    }
                  >
                    <option value="">Select source</option>
                    {sourceOptions.map((centre) => (
                      <option key={centre.id} value={centre.id}>
                        {centre.name} ({centre.code})
                      </option>
                    ))}
                  </select>
                </Field>
              )}
            <Field label="State">
              <select
                aria-label="State"
                style={inputStyle}
                value={draft.state}
                onChange={(event) =>
                  changeState(event.target.value as AustralianState | "")
                }
              >
                <option value="">Select state</option>
                {STATE_OPTIONS.map((state) => (
                  <option key={state} value={state}>
                    {state}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Timezone">
              <input
                aria-label="Timezone"
                style={inputStyle}
                value={draft.timezone}
                onChange={(event) =>
                  updateDraft("timezone", event.target.value)
                }
              />
            </Field>
            <Field label="Street address">
              <input
                aria-label="Street address"
                style={inputStyle}
                value={draft.streetAddress}
                onChange={(event) =>
                  updateDraft("streetAddress", event.target.value)
                }
              />
            </Field>
            <Field label="Suburb">
              <input
                aria-label="Suburb"
                style={inputStyle}
                value={draft.suburb}
                onChange={(event) => updateDraft("suburb", event.target.value)}
              />
            </Field>
            <Field label="Postcode">
              <input
                aria-label="Postcode"
                style={inputStyle}
                value={draft.postcode}
                onChange={(event) =>
                  updateDraft("postcode", event.target.value)
                }
              />
            </Field>
            <Field label="Notes">
              <input
                aria-label="Notes"
                style={inputStyle}
                value={draft.notes}
                onChange={(event) => updateDraft("notes", event.target.value)}
              />
            </Field>
          </div>

          {formError && (
            <p role="alert" className="error" style={{ marginTop: 14 }}>
              {formError}
            </p>
          )}
          <div className="row" style={{ marginTop: 16, gap: 8 }}>
            <button
              className="btn btn-primary"
              type="submit"
              disabled={isSaving}
            >
              {isSaving
                ? "Saving…"
                : isEditing
                  ? "Save centre"
                  : "Create centre"}
            </button>
            {!isEditing && (
              <button
                className="btn btn-ghost"
                type="button"
                onClick={cancelEditing}
              >
                Clear
              </button>
            )}
          </div>
        </form>
      )}

      <section
        className="card card-pad"
        aria-labelledby="active-centres-heading"
      >
        <div
          className="row"
          style={{ justifyContent: "space-between", gap: 12 }}
        >
          <h2 className="sec" id="active-centres-heading">
            Active centres
          </h2>
          <span className="faint">{sortedCentres.length} listed</span>
        </div>
        {sortedCentres.length === 0 ? (
          <p className="faint" style={{ marginTop: 16 }}>
            No active centres are available to your role.
          </p>
        ) : (
          <div style={{ overflowX: "auto", marginTop: 14 }}>
            <table className="tbl" style={{ minWidth: 720 }}>
              <thead>
                <tr>
                  <th>Centre</th>
                  <th>Type</th>
                  <th>Catalogue owner</th>
                  <th>Location</th>
                  {hasWritableCentres && <th aria-label="Actions" />}
                </tr>
              </thead>
              <tbody>
                {sortedCentres.map((centre) => {
                  const parent = parentName(centre);
                  return (
                    <tr key={centre.id}>
                      <td>
                        <strong>{centre.name}</strong>
                        <div className="faint">{centre.code}</div>
                      </td>
                      <td>
                        <Badge kind={badgeKind(centre)}>
                          {roleLabel(centre)}
                        </Badge>
                      </td>
                      <td>
                        <span>
                          {parent
                            ? `Parent catalogue: ${parent}`
                            : centre.classification === "SATSANG"
                              ? `Parent catalogue: ${centre.name}`
                              : "No catalogue"}
                        </span>
                      </td>
                      <td>
                        {[centre.suburb, centre.state]
                          .filter(Boolean)
                          .join(", ") || "—"}
                      </td>
                      {hasWritableCentres && (
                        <td>
                          {canWriteInCentre(centre.id) ? (
                            <div
                              className="row"
                              style={{ justifyContent: "flex-end", gap: 8 }}
                            >
                              <button
                                className="btn btn-ghost"
                                type="button"
                                aria-label={`Edit ${centre.name}`}
                                onClick={() => startEditing(centre)}
                              >
                                Edit
                              </button>
                              <button
                                className="btn btn-ghost"
                                type="button"
                                aria-label={`Deactivate ${centre.name}`}
                                onClick={() => void deactivate(centre)}
                                disabled={deactivateCentre.isPending}
                              >
                                Deactivate
                              </button>
                            </div>
                          ) : (
                            <span className="faint">Read only</span>
                          )}
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
