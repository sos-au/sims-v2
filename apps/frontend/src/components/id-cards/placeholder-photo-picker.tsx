"use client";

import * as React from "react";

/** Per-row choice to print the gender-based placeholder instead of a photo. */
export function PlaceholderPhotoOption({
  name,
  checked,
  onChange,
}: {
  name: string;
  checked: boolean;
  onChange: () => void;
}) {
  const id = React.useId();
  return (
    <div className="id-card-placeholder-option">
      <input id={id} type="checkbox" checked={checked} onChange={onChange} />
      <label htmlFor={id}>
        Use gender-based placeholder
        <span className="sr-only"> for {name}</span>
      </label>
    </div>
  );
}

export function PlaceholderReasonField({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  const id = React.useId();
  return (
    <div className="id-card-placeholder-reason">
      <label htmlFor={id}>
        Reason for using placeholder photos <span aria-hidden="true">*</span>
      </label>
      <input
        id={id}
        className="toolbar-select"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        maxLength={500}
        aria-required="true"
        aria-describedby={`${id}-hint`}
      />
      <p id={`${id}-hint`} className="faint">
        The reason is stored with the print batch.
      </p>
    </div>
  );
}
