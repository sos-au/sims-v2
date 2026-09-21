"use client";

/** State-scoped canonical suburb selector with a derived, read-only postcode. */
import * as React from "react";
import { useSuburbs } from "@/lib/suburbs-api";

const postcodeStyle: React.CSSProperties = {
  height: 34,
  padding: "0 10px",
  borderRadius: 9,
  border: "1px solid var(--line)",
  background: "var(--paper-2)",
  fontSize: 13,
  color: "var(--ink-soft)",
  width: "100%",
};

export function SuburbInput({
  value,
  onChange,
  state,
  style,
  placeholder,
  required = false,
}: {
  value: string;
  onChange: (v: string) => void;
  state: string | null | undefined;
  style?: React.CSSProperties;
  placeholder?: string;
  required?: boolean;
}) {
  const { data: suburbs = [], isLoading, isError } = useSuburbs(state);
  const selected = suburbs.find(
    (suburb) =>
      suburb.name.toLocaleLowerCase() === value.trim().toLocaleLowerCase(),
  );
  const selectValue = selected?.name ?? "";
  const unavailableValue = value.trim() && !selected;

  return (
    <div style={{ display: "grid", gap: 6, width: "100%" }}>
      <select
        aria-label={placeholder ?? "Suburb"}
        required={required}
        style={style}
        value={selectValue}
        disabled={!state || isLoading || isError}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">
          {isLoading
            ? "Loading suburbs…"
            : !state
              ? "Select a centre first"
              : "Select a suburb"}
        </option>
        {suburbs.map((suburb) => (
          <option
            key={`${suburb.name}-${suburb.postcode ?? ""}`}
            value={suburb.name}
          >
            {suburb.name}
          </option>
        ))}
      </select>
      <label style={{ display: "grid", gap: 4 }}>
        <span className="label">Postcode</span>
        <input
          aria-label="Postcode (derived from suburb)"
          readOnly
          tabIndex={-1}
          style={{
            ...postcodeStyle,
            ...(style ? { fontSize: style.fontSize } : {}),
          }}
          value={selected?.postcode ?? ""}
          placeholder="Auto-filled"
        />
      </label>
      {isError && (
        <span role="alert" className="faint" style={{ fontSize: 12 }}>
          Could not load suburbs. Try again.
        </span>
      )}
      {unavailableValue && (
        <span
          role="status"
          className="faint"
          style={{ fontSize: 12, color: "var(--danger)" }}
        >
          This suburb is not in the canonical list. Choose a suburb from the
          list.
        </span>
      )}
    </div>
  );
}
