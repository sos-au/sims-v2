"use client";

/**
 * FamilySearchCombobox — typeahead picker for existing households.
 *
 * Debounced server search via GET /families; combobox keyboard and pointer
 * behaviour matches FilterCombobox.
 */
import {
  ActionButton as SimsActionButton,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";

import type { FamilyItem } from "@/lib/api-types";
import { familyOptionLabel } from "@/lib/family-utils";
import { useFamilies } from "@/lib/sangat-api";

const FAMILY_OPTION_LIMIT = 50;
const DEBOUNCE_MS = 250;

export function FamilySearchCombobox({
  centreId,
  value,
  onChange,
  pinnedFamilies = [],
  placeholder = "Search family name, suburb or phone…",
  disabled = false,
  style,
  className,
  id,
  "aria-label": ariaLabel = "Find existing family",
}: {
  centreId: string | null;
  value: string;
  onChange: (familyId: string, family: FamilyItem) => void;
  pinnedFamilies?: FamilyItem[];
  placeholder?: string;
  disabled?: boolean;
  style?: React.CSSProperties;
  className?: string;
  id?: string;
  "aria-label"?: string;
}) {
  const rootRef = React.useRef<HTMLDivElement>(null);
  const inputRef = React.useRef<HTMLInputElement>(null);
  const listId = React.useId();
  const [open, setOpen] = React.useState(false);
  const [draft, setDraft] = React.useState<string | null>(null);
  const [searchInput, setSearchInput] = React.useState("");
  const [debouncedSearch, setDebouncedSearch] = React.useState("");
  const [highlight, setHighlight] = React.useState(0);

  React.useEffect(() => {
    const timeout = window.setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
    }, DEBOUNCE_MS);
    return () => window.clearTimeout(timeout);
  }, [searchInput]);

  const {
    data: families = [],
    isFetching,
    isError,
    refetch,
  } = useFamilies({
    centreId,
    search: debouncedSearch,
    limit: FAMILY_OPTION_LIMIT,
  });

  const options = React.useMemo(() => {
    const byId = new Map<string, FamilyItem>();
    for (const family of pinnedFamilies) {
      byId.set(family.id, family);
    }
    for (const family of families) {
      byId.set(family.id, family);
    }
    return Array.from(byId.values());
  }, [families, pinnedFamilies]);

  const selectedFamily = options.find((family) => family.id === value) ?? null;
  const selectedLabel = selectedFamily ? familyOptionLabel(selectedFamily) : "";
  const query = draft ?? (open ? searchInput : selectedLabel);
  const lookupPending =
    searchInput.trim() !== debouncedSearch || (isFetching && open);

  const rowCount = options.length;
  const highlightIndex = Math.min(highlight, Math.max(rowCount - 1, 0));

  const settleQuery = React.useEffectEvent(() => {
    setDraft(null);
    setSearchInput("");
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

  function commit(family: FamilyItem) {
    onChange(family.id, family);
    setDraft(null);
    setSearchInput("");
    setOpen(false);
    setHighlight(0);
  }

  function onKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setOpen(true);
      setHighlight((index) => Math.min(index + 1, Math.max(rowCount - 1, 0)));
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
      const choice = options[highlightIndex];
      if (choice) commit(choice);
      else {
        settleQuery();
        setOpen(false);
      }
      return;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      settleQuery();
      setOpen(false);
      inputRef.current?.blur();
    }
  }

  return (
    <div
      ref={rootRef}
      className={className}
      style={{ position: "relative", flex: 1, minWidth: 280, ...style }}
    >
      <input
        ref={inputRef}
        id={id}
        role="combobox"
        aria-label={ariaLabel}
        aria-expanded={open}
        aria-autocomplete="list"
        aria-controls={listId}
        autoComplete="off"
        maxLength={100}
        disabled={disabled}
        value={query}
        placeholder={placeholder}
        onFocus={() => {
          setOpen(true);
          setHighlight(0);
        }}
        onChange={(event) => {
          setDraft(event.target.value);
          setSearchInput(event.target.value);
          setOpen(true);
          setHighlight(0);
        }}
        onKeyDown={onKeyDown}
        style={{
          border: "1px solid var(--line-strong)",
          borderRadius: 9,
          padding: "9px 12px",
          fontSize: 14,
          color: "var(--ink)",
          background: "var(--surface)",
          outline: "none",
          width: "100%",
        }}
      />
      {open ? (
        <SimsSurface
          id={listId}
          role="listbox"
          className="card filter-combobox-menu"
          style={{
            position: "absolute",
            top: "calc(100% + 4px)",
            left: 0,
            right: 0,
            maxHeight: 280,
            overflowY: "auto",
            zIndex: 40,
            padding: 4,
            boxShadow: "var(--shadow-lg)",
          }}
        >
          {isError ? (
            <div style={{ padding: "8px 9px" }}>
              <p
                className="faint"
                style={{ fontSize: 12.5, margin: "0 0 8px" }}
              >
                Could not load families.
              </p>
              <SimsActionButton
                type="button"
                className="btn btn-ghost btn-sm"
                onMouseDown={(event) => {
                  event.preventDefault();
                  void refetch();
                }}
              >
                Retry
              </SimsActionButton>
            </div>
          ) : lookupPending ? (
            <div className="faint" style={{ padding: "8px 9px", fontSize: 12 }}>
              Searching families…
            </div>
          ) : options.length === 0 ? (
            <div className="faint" style={{ padding: "8px 9px", fontSize: 12 }}>
              {debouncedSearch
                ? "No families match your search."
                : "Type to search families."}
            </div>
          ) : (
            <>
              {debouncedSearch && options.length >= FAMILY_OPTION_LIMIT ? (
                <div
                  className="faint"
                  style={{ padding: "6px 9px 4px", fontSize: 11.5 }}
                >
                  Showing first {FAMILY_OPTION_LIMIT} matches. Refine search for
                  more.
                </div>
              ) : null}
              {options.map((family, index) => {
                const selected = family.id === value;
                return (
                  <button
                    key={family.id}
                    type="button"
                    role="option"
                    aria-selected={selected}
                    onMouseDown={(event) => {
                      event.preventDefault();
                      commit(family);
                    }}
                    onMouseEnter={() => setHighlight(index)}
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
                        highlightIndex === index
                          ? "var(--filter-accent-soft, var(--indigo-tint))"
                          : "transparent",
                      color: selected
                        ? "var(--filter-accent, var(--indigo-700))"
                        : "var(--ink)",
                    }}
                  >
                    {familyOptionLabel(family)}
                  </button>
                );
              })}
            </>
          )}
        </SimsSurface>
      ) : null}
    </div>
  );
}
