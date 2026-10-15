"use client";

/** State-scoped canonical suburb selector with a derived, read-only postcode. */
import * as React from "react";
import { useSuburbs } from "@/lib/suburbs-api";

/** The select carried no styling of its own, so a caller that passed none got
 *  a borderless control that did not read as a dropdown. Callers may still
 *  override by passing `style`. */
const selectStyle: React.CSSProperties = {
  border: "1px solid var(--line-strong)",
  borderRadius: 9,
  padding: "9px 12px",
  fontSize: 14,
  color: "var(--ink)",
  background: "var(--surface)",
  outline: "none",
  width: "100%",
};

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
  inline = false,
  showPostcodeLabel = !inline,
  postcodePlaceholder = "Postcode",
}: {
  value: string;
  onChange: (v: string) => void;
  state: string | null | undefined;
  style?: React.CSSProperties;
  placeholder?: string;
  required?: boolean;
  /** Place suburb and postcode side by side. */
  inline?: boolean;
  showPostcodeLabel?: boolean;
  postcodePlaceholder?: string;
}) {
  const { data: suburbs = [], isLoading, isError } = useSuburbs(state);
  const selected = suburbs.find(
    (suburb) =>
      suburb.name.toLocaleLowerCase() === value.trim().toLocaleLowerCase(),
  );
  const selectValue = selected?.name ?? "";
  const unavailableValue = value.trim() && !selected;

  const select = (
    <select
      aria-label={placeholder ?? "Suburb"}
      required={required}
      style={{
        ...selectStyle,
        ...style,
        ...(inline ? { flex: 1, minWidth: 0 } : null),
      }}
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
  );

  const postcodeInput = (
    <input
      className="input-readonly"
      aria-label="Postcode (derived from suburb)"
      readOnly
      tabIndex={-1}
      style={{
        ...postcodeStyle,
        ...(style
          ? {
              fontSize: style.fontSize,
              height: undefined,
              padding: style.padding,
            }
          : {}),
        ...(inline
          ? {
              flex: "0 0 120px",
              width: 120,
              height: undefined,
              padding: style?.padding ?? postcodeStyle.padding,
            }
          : null),
      }}
      value={selected?.postcode ?? ""}
      placeholder={postcodePlaceholder}
    />
  );

  const postcode = showPostcodeLabel ? (
    <label
      style={{
        display: "grid",
        gap: 4,
        ...(inline ? { flex: "0 0 120px" } : null),
      }}
    >
      <span className="label">Postcode</span>
      {postcodeInput}
    </label>
  ) : (
    postcodeInput
  );

  return (
    <div
      style={{
        display: inline ? "flex" : "grid",
        gap: 6,
        width: "100%",
        alignItems: inline ? "center" : undefined,
        flexWrap: inline ? "wrap" : undefined,
      }}
    >
      {select}
      {postcode}
      {isError && (
        <span
          role="alert"
          className="faint"
          style={{ fontSize: 12, ...(inline ? { flexBasis: "100%" } : null) }}
        >
          Could not load suburbs. Try again.
        </span>
      )}
      {unavailableValue && (
        <span
          role="status"
          className="faint"
          style={{
            fontSize: 12,
            color: "var(--danger)",
            ...(inline ? { flexBasis: "100%" } : null),
          }}
        >
          This suburb is not in the canonical list. Choose a suburb from the
          list.
        </span>
      )}
    </div>
  );
}
