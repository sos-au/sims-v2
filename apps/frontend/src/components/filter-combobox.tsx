"use client";

/**
 * FilterCombobox — labelled typeahead for list filters with a closed option set.
 *
 * Typing narrows existing options; a value is committed only when the operator
 * picks one (or clears). Free-typed text that is not in the list never becomes
 * the filter value.
 */
import * as React from "react";

import type { FilterOption } from "@/components/filter-select";

export function FilterCombobox({
  label,
  value,
  onChange,
  options,
  allLabel = "All",
  placeholder,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: FilterOption[];
  allLabel?: string;
  placeholder?: string;
}) {
  const rootRef = React.useRef<HTMLDivElement>(null);
  const inputRef = React.useRef<HTMLInputElement>(null);
  const listId = React.useId();
  const [open, setOpen] = React.useState(false);
  const [query, setQuery] = React.useState(value);
  const [highlight, setHighlight] = React.useState(0);

  React.useEffect(() => {
    setQuery(value);
  }, [value]);

  const selectedLabel =
    options.find((option) => option.value === value)?.label ?? value;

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

  React.useEffect(() => {
    setHighlight(0);
  }, [query, open, filtered.length]);

  const settleQuery = React.useEffectEvent(() => {
    const trimmed = query.trim();
    if (!trimmed) {
      if (value) onChange("");
      setQuery("");
      return;
    }
    const exact = options.find(
      (option) =>
        option.label.toLowerCase() === trimmed.toLowerCase() ||
        option.value.toLowerCase() === trimmed.toLowerCase(),
    );
    if (exact) {
      if (exact.value !== value) onChange(exact.value);
      setQuery(exact.label);
      return;
    }
    setQuery(value);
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
    setQuery(next);
    setOpen(false);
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
      if (highlight === 0) {
        commit("");
        return;
      }
      const choice = filtered[highlight - 1];
      if (choice) commit(choice.value);
      else {
        settleQuery();
        setOpen(false);
      }
      return;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      setQuery(value);
      setOpen(false);
      inputRef.current?.blur();
    }
  }

  const active = Boolean(value);

  return (
    <div
      ref={rootRef}
      className="row"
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
          aria-expanded={open}
          aria-autocomplete="list"
          aria-controls={listId}
          autoComplete="off"
          value={query}
          placeholder={placeholder ?? allLabel}
          onFocus={() => setOpen(true)}
          onChange={(event) => {
            setQuery(event.target.value);
            setOpen(true);
          }}
          onKeyDown={onKeyDown}
          style={{
            border: "1px solid var(--line)",
            borderRadius: 8,
            padding: "5px 28px 5px 9px",
            fontSize: 12.5,
            fontWeight: 600,
            color: active ? "var(--indigo-700)" : "var(--ink-soft)",
            background: active ? "var(--indigo-tint)" : "var(--paper-2)",
            borderColor: active ? "var(--indigo)" : "var(--line)",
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
          <div
            id={listId}
            role="listbox"
            className="card"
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
              style={optionStyle(!value, highlight === 0)}
            >
              {allLabel}
            </button>
            {filtered.length === 0 ? (
              <div
                className="faint"
                style={{ padding: "8px 10px", fontSize: 12 }}
              >
                No matching suburbs
              </div>
            ) : (
              filtered.map((option, index) => (
                <button
                  key={option.value}
                  type="button"
                  role="option"
                  aria-selected={option.value === value}
                  onMouseDown={(event) => {
                    event.preventDefault();
                    commit(option.value);
                  }}
                  onMouseEnter={() => setHighlight(index + 1)}
                  style={optionStyle(
                    option.value === value,
                    highlight === index + 1,
                  )}
                >
                  {option.label}
                </button>
              ))
            )}
          </div>
        ) : null}
      </div>
    </div>
  );
}

function optionStyle(
  selected: boolean,
  highlighted: boolean,
): React.CSSProperties {
  return {
    display: "block",
    width: "100%",
    textAlign: "left",
    border: "none",
    borderRadius: 7,
    padding: "7px 10px",
    fontSize: 12.5,
    fontWeight: selected ? 700 : 600,
    color: "var(--ink)",
    background: highlighted
      ? "var(--indigo-tint2)"
      : selected
        ? "var(--indigo-tint)"
        : "transparent",
    cursor: "pointer",
  };
}
