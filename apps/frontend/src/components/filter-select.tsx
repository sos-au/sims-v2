"use client";

/**
 * FilterSelect — a compact, labelled dropdown for list-page field filters.
 *
 * Clinic admins filter by picking values, never by free-typing, so every
 * field filter on the sevadars / sangat / waitlist lists renders through this:
 * a muted inline label + a native <select> styled to match the toolbar chips.
 * The first option ("All …") clears the filter by emitting an empty string.
 */
import * as React from "react";

export interface FilterOption {
  value: string;
  label: string;
}

export function FilterSelect({
  label,
  value,
  onChange,
  options,
  allLabel = "All",
  className,
  disabled = false,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: FilterOption[];
  allLabel?: string;
  className?: string;
  disabled?: boolean;
}) {
  return (
    <label
      className={className ? `row ${className}` : "row"}
      style={{
        gap: 6,
        alignItems: "center",
        fontSize: 12.5,
        color: "var(--ink-mute)",
      }}
    >
      <span style={{ fontWeight: 600 }}>{label}</span>
      <select
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        style={{
          border: "1px solid var(--line)",
          borderRadius: 8,
          padding: "5px 9px",
          fontSize: 12.5,
          fontWeight: 600,
          color: value
            ? "var(--filter-accent, var(--indigo-700))"
            : "var(--ink-soft)",
          background: value
            ? "var(--filter-accent-soft, var(--indigo-tint))"
            : "var(--filter-surface, var(--paper-2))",
          borderColor: value
            ? "var(--filter-border, var(--indigo))"
            : "var(--line)",
          outline: "none",
          cursor: disabled ? "not-allowed" : "pointer",
          opacity: disabled ? 0.65 : 1,
        }}
      >
        <option value="">{allLabel}</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}
