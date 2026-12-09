import {
  ActionButton as SimsActionButton,
  SectionSurface as SimsSectionSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import { Icon } from "@/components/icon";
import {
  OTHER_CONTACT_RELATIONSHIPS,
  parentContactError,
  type ContactRow,
} from "@/lib/sevadar-contact-utils";
import { InlineFeedback } from "@/components/feedback/inline-feedback";

const inputStyle: React.CSSProperties = {
  border: "1px solid var(--line-strong)",
  borderRadius: 9,
  padding: "9px 12px",
  fontSize: 14,
  color: "var(--ink)",
  background: "var(--surface)",
  outline: "none",
  width: "100%",
};

export type ContactPatch = Partial<
  Pick<ContactRow, "name" | "phone" | "relationship" | "is_primary">
>;
export type SevadarContactFieldsProps = {
  parentContacts: ContactRow[];
  otherContacts: ContactRow[];
  showParentContacts: boolean;
  parentRequired: boolean;
  onParentChange: (key: string, patch: ContactPatch) => void;
  onOtherChange: (key: string, patch: ContactPatch) => void;
  onAddOther: () => void;
  onRemoveOther: (key: string) => void;
};

export function SevadarContactFields({
  parentContacts,
  otherContacts,
  showParentContacts,
  parentRequired,
  onParentChange,
  onOtherChange,
  onAddOther,
  onRemoveOther,
}: SevadarContactFieldsProps) {
  return (
    <>
      {showParentContacts && (
        <SimsSectionSurface
          className="card card-pad sevadar-contact-card"
          aria-labelledby="parent-contacts-heading"
        >
          <div className="row sevadar-contact-heading">
            <div>
              <h2
                id="parent-contacts-heading"
                className="sec"
                style={{ fontSize: 14 }}
              >
                Parent/guardian contact details
              </h2>
              <p className="faint sevadar-contact-help">
                Use the two parent fields from the paper application. Complete
                the first row for an Active Sevadar under 14.
              </p>
            </div>
            {parentRequired && (
              <span className="sevadar-contact-badge">Required</span>
            )}
          </div>
          <div className="col" style={{ gap: 12 }}>
            {parentContacts.map((row, index) => {
              const error = parentContactError(
                row,
                parentRequired && index === 0,
                index + 1,
              );
              const errorId = `parent-contact-${row.key}-error`;
              return (
                <div key={row.key} className="sevadar-parent-contact-row">
                  <div className="sevadar-parent-contact-slot">
                    <strong>Parent/guardian {index + 1}</strong>
                    {index === 1 && <span className="faint">Optional</span>}
                  </div>
                  <ContactField
                    id={`parent-contact-${row.key}-name`}
                    label="Name"
                    required={parentRequired && index === 0}
                    autoComplete="name"
                    value={row.name}
                    error={error}
                    errorId={errorId}
                    onChange={(name) => onParentChange(row.key, { name })}
                  />
                  <ContactField
                    id={`parent-contact-${row.key}-phone`}
                    label="Phone"
                    type="tel"
                    autoComplete="tel"
                    required={parentRequired && index === 0}
                    value={row.phone}
                    error={error}
                    errorId={errorId}
                    onChange={(phone) => onParentChange(row.key, { phone })}
                  />
                  {error && (
                    <InlineFeedback
                      id={errorId}
                      className="sevadar-contact-error"
                      variant="error"
                      description={error}
                    />
                  )}
                </div>
              );
            })}
          </div>
        </SimsSectionSurface>
      )}

      <SimsSectionSurface
        className="card card-pad sevadar-contact-card"
        aria-labelledby="other-contacts-heading"
      >
        <div className="row sevadar-contact-heading">
          <div>
            <h2
              id="other-contacts-heading"
              className="sec"
              style={{ fontSize: 14 }}
            >
              Other emergency contacts
            </h2>
            <p className="faint sevadar-contact-help">
              Add a spouse, sibling, family member, friend or another emergency
              contact. Use the parent section above for parents and guardians.
            </p>
          </div>
          <SimsActionButton
            type="button"
            className="btn btn-soft btn-sm"
            onClick={onAddOther}
          >
            <Icon name="plus" /> Add other contact
          </SimsActionButton>
        </div>

        {otherContacts.length === 0 ? (
          <p className="faint sevadar-contact-empty">
            No other emergency contacts yet.
          </p>
        ) : (
          <div className="col" style={{ gap: 12 }}>
            {otherContacts.map((row) => {
              const error = otherContactError(row);
              const errorId = `other-contact-${row.key}-error`;
              return (
                <div key={row.key} className="sevadar-other-contact-row">
                  <div className="task8-repeatable-grid">
                    <ContactField
                      id={`other-contact-${row.key}-name`}
                      label="Name"
                      autoComplete="name"
                      value={row.name}
                      error={error}
                      errorId={errorId}
                      onChange={(name) => onOtherChange(row.key, { name })}
                    />
                    <ContactField
                      id={`other-contact-${row.key}-phone`}
                      label="Phone"
                      type="tel"
                      autoComplete="tel"
                      value={row.phone}
                      error={error}
                      errorId={errorId}
                      onChange={(phone) => onOtherChange(row.key, { phone })}
                    />
                    <label
                      className="col"
                      style={{ gap: 6 }}
                      htmlFor={`other-contact-${row.key}-relationship`}
                    >
                      <span
                        style={{
                          fontSize: 12.5,
                          fontWeight: 700,
                          color: "var(--ink-soft)",
                        }}
                      >
                        Relationship
                      </span>
                      <select
                        id={`other-contact-${row.key}-relationship`}
                        style={inputStyle}
                        value={row.relationship}
                        onChange={(event) =>
                          onOtherChange(row.key, {
                            relationship: event.target.value,
                          })
                        }
                      >
                        {relationshipOptions(row.relationship).map(
                          ([value, label]) => (
                            <option key={value || "none"} value={value}>
                              {label}
                            </option>
                          ),
                        )}
                      </select>
                    </label>
                    <label
                      className="row sevadar-primary-contact"
                      htmlFor={`other-contact-${row.key}-primary`}
                    >
                      <input
                        id={`other-contact-${row.key}-primary`}
                        type="checkbox"
                        checked={row.is_primary}
                        onChange={(event) =>
                          onOtherChange(row.key, {
                            is_primary: event.target.checked,
                          })
                        }
                      />
                      Primary
                    </label>
                    <SimsActionButton
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => onRemoveOther(row.key)}
                      aria-label={`Remove ${row.name || "other emergency contact"}`}
                      style={{ height: 38 }}
                    >
                      <Icon name="x" />
                    </SimsActionButton>
                  </div>
                  {error && (
                    <InlineFeedback
                      id={errorId}
                      className="sevadar-contact-error"
                      variant="error"
                      description={error}
                    />
                  )}
                </div>
              );
            })}
          </div>
        )}
      </SimsSectionSurface>
    </>
  );
}

function ContactField({
  id,
  label,
  type = "text",
  autoComplete,
  required = false,
  value,
  error,
  errorId,
  onChange,
}: {
  id: string;
  label: string;
  type?: React.HTMLInputTypeAttribute;
  autoComplete?: string;
  required?: boolean;
  value: string;
  error: string | null;
  errorId: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="col" style={{ gap: 6 }} htmlFor={id}>
      <span
        style={{ fontSize: 12.5, fontWeight: 700, color: "var(--ink-soft)" }}
      >
        {label}
        {required && <span style={{ color: "var(--discont)" }}> *</span>}
      </span>
      <input
        id={id}
        type={type}
        autoComplete={autoComplete}
        style={inputStyle}
        value={value}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errorId : undefined}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}

function otherContactError(row: ContactRow): string | null {
  const hasName = Boolean(row.name.trim());
  const hasPhone = Boolean(row.phone.trim());
  return !hasName && hasPhone ? "Enter a name for this contact." : null;
}

function relationshipOptions(
  current: string,
): readonly (readonly [string, string])[] {
  const options: (readonly [string, string])[] = [
    ["", "Select…"],
    ...OTHER_CONTACT_RELATIONSHIPS,
  ];
  if (current === "PARENT") options.push(["PARENT", "Parent (saved record)"]);
  if (current === "GUARDIAN")
    options.push(["GUARDIAN", "Guardian (saved record)"]);
  return options;
}
