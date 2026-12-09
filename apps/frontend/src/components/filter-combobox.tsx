"use client";

/**
 * FilterCombobox — labelled typeahead for list filters with a closed option set.
 *
 * Typing narrows existing options; a value is committed only when the operator
 * picks one (or clears). Free-typed text that is not in the list never becomes
 * the filter value.
 */
import { Surface as SimsSurface } from "@/components/ui/material-controls";
import * as React from "react";

import type { FilterOption } from "@/components/filter-select";

export function FilterCombobox({
  label,
  value,
  onChange,
  options,
  allLabel = "All",
  placeholder,
  required = false,
  className,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: FilterOption[];
  allLabel?: string;
  placeholder?: string;
  required?: boolean;
  className?: string;
}) {
  const rootRef = React.useRef<HTMLDivElement>(null);
  const inputRef = React.useRef<HTMLInputElement>(null);
  const listId = React.useId();
  const [open, setOpen] = React.useState(false);
  const [draft, setDraft] = React.useState<string | null>(null);
  const [highlight, setHighlight] = React.useState(0);

  const selectedLabel =
    options.find((option) => option.value === value)?.label ?? value;
  const query = draft ?? selectedLabel;

  const filtered = React.useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q || q === selectedLabel.toLowerCase()) return options;
    return options.filter(
      (option) =>
        option.label.toLowerCase().includes(q) ||
        option.value.toLowerCase().includes(q),
    );
  }, [options, query, selectedLabel]);

  // Row 0 is the clear/"Any" action; remaining rows are filtered options.
  const rowCount = filtered.length + 1;
  const highlightIndex = Math.min(highlight, Math.max(rowCount - 1, 0));

  const settleQuery = React.useEffectEvent(() => {
    const trimmed = query.trim();
    if (!trimmed) {
      if (value) onChange("");
      setDraft(null);
      return;
    }
    const exact = options.find(
      (option) =>
        option.label.toLowerCase() === trimmed.toLowerCase() ||
        option.value.toLowerCase() === trimmed.toLowerCase(),
    );
    if (exact) {
      if (exact.value !== value) onChange(exact.value);
      setDraft(null);
      return;
    }
    setDraft(null);
  });

  React.useEffect(() => {
    if (!open) return;
    function onPointerDown(event: MouseEvent) {
      if (rootRef.current?.contains(event.target as Node)) return;
      settleQuery();
      setOpen(false);
    }
    document.addEventListener("mousedown", onPointerDown);
    return () => document.removeEventListener("mousedown", onPointerDown);
  }, [open]);

  function commit(next: string) {
    onChange(next);
    setDraft(null);
    setOpen(false);
    setHighlight(0);
  }

  function onKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setOpen(true);
      setHighlight((index) => Math.min(index + 1, rowCount - 1));
      return;
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      setOpen(true);
      setHighlight((index) => Math.max(index - 1, 0));
      return;
    }
    if (event.key === "Enter") {
      event.preventDefault();
      if (!open) {
        setOpen(true);
        return;
      }
      if (highlightIndex === 0) {
        commit("");
        return;
      }
      const choice = filtered[highlightIndex - 1];
      if (choice) commit(choice.value);
      else {
        settleQuery();
        setOpen(false);
      }
      return;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      setDraft(null);
      setOpen(false);
      inputRef.current?.blur();
    }
  }

  const active = Boolean(value);

  return (
    <div
      ref={rootRef}
      className={className ? `row ${className}` : "row"}
      style={{
        gap: 6,
        alignItems: "center",
        fontSize: 12.5,
        color: "var(--ink-mute)",
        position: "relative",
      }}
    >
      <span style={{ fontWeight: 600 }}>{label}</span>
      <div style={{ position: "relative" }}>
        <input
          ref={inputRef}
          role="combobox"
          aria-label={label}
          aria-expanded={open}
          aria-autocomplete="list"
          aria-controls={listId}
          aria-required={required}
          autoComplete="off"
          value={query}
          placeholder={placeholder ?? allLabel}
          onFocus={() => {
            setOpen(true);
            setHighlight(0);
          }}
          onChange={(event) => {
            setDraft(event.target.value);
            setOpen(true);
            setHighlight(0);
          }}
          onKeyDown={onKeyDown}
          style={{
            border: "1px solid var(--line)",
            borderRadius: 8,
            padding: "5px 28px 5px 9px",
            fontSize: 12.5,
            fontWeight: 600,
            color: active
              ? "var(--filter-accent, var(--indigo-700))"
              : "var(--ink-soft)",
            background: active
              ? "var(--filter-accent-soft, var(--indigo-tint))"
              : "var(--filter-surface, var(--paper-2))",
            borderColor: active
              ? "var(--filter-border, var(--indigo))"
              : "var(--line)",
            outline: "none",
            width: 160,
          }}
        />
        {active ? (
          <button
            type="button"
            aria-label={`Clear ${label}`}
            onMouseDown={(event) => {
              event.preventDefault();
              commit("");
            }}
            style={{
              position: "absolute",
              right: 4,
              top: "50%",
              transform: "translateY(-50%)",
              border: "none",
              background: "transparent",
              color: "var(--ink-mute)",
              cursor: "pointer",
              fontSize: 14,
              lineHeight: 1,
              padding: "2px 4px",
            }}
          >
            ×
          </button>
        ) : null}
        {open ? (
          <SimsSurface
            id={listId}
            role="listbox"
            className="card filter-combobox-menu"
            style={{
              position: "absolute",
              top: "calc(100% + 4px)",
              left: 0,
              minWidth: "100%",
              width: "max-content",
              maxWidth: 280,
              maxHeight: 240,
              overflowY: "auto",
              zIndex: 40,
              padding: 4,
              boxShadow: "var(--shadow-lg)",
            }}
          >
            <button
              type="button"
              role="option"
              aria-selected={!value}
              onMouseDown={(event) => {
                event.preventDefault();
                commit("");
              }}
              onMouseEnter={() => setHighlight(0)}
              style={{
                display: "block",
                width: "100%",
                textAlign: "left",
                border: "none",
                borderRadius: 6,
                padding: "7px 9px",
                fontSize: 12.5,
                fontWeight: 600,
                cursor: "pointer",
                background:
                  highlightIndex === 0
                    ? "var(--filter-accent-soft, var(--indigo-tint))"
                    : "transparent",
                color: "var(--ink)",
              }}
            >
              {allLabel}
            </button>
            {filtered.map((option, index) => {
              const selected = option.value === value;
              const row = index + 1;
              return (
                <button
                  key={option.value}
                  type="button"
                  role="option"
                  aria-selected={selected}
                  onMouseDown={(event) => {
                    event.preventDefault();
                    commit(option.value);
                  }}
                  onMouseEnter={() => setHighlight(row)}
                  style={{
                    display: "block",
                    width: "100%",
                    textAlign: "left",
                    border: "none",
                    borderRadius: 6,
                    padding: "7px 9px",
                    fontSize: 12.5,
                    fontWeight: selected ? 700 : 500,
                    cursor: "pointer",
                    background:
                      highlightIndex === row
                        ? "var(--filter-accent-soft, var(--indigo-tint))"
                        : "transparent",
                    color: selected
                      ? "var(--filter-accent, var(--indigo-700))"
                      : "var(--ink)",
                  }}
                >
                  {option.label}
                </button>
              );
            })}
            {filtered.length === 0 ? (
              <div
                className="faint"
                style={{ padding: "8px 9px", fontSize: 12 }}
              >
                No matching suburbs
              </div>
            ) : null}
          </SimsSurface>
        ) : null}
      </div>
    </div>
  );
}
