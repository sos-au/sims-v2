"use client";

import * as React from "react";
import type { LanguageCatalogItem } from "@/lib/api-types";

export const PRIMARY_LANGUAGE_CODES = ["english", "hindi", "punjabi"] as const;

const primaryOrder = new Map<string, number>(
  PRIMARY_LANGUAGE_CODES.map((code, index) => [code, index]),
);
type LanguageSelectorProps = {
  languages: LanguageCatalogItem[];
  selectedIds: string[];
  onChange: (selectedIds: string[]) => void;
  isLoading?: boolean;
  isError?: boolean;
};

type PartitionedLanguages = {
  primary: LanguageCatalogItem[];
  other: LanguageCatalogItem[];
};

export function partitionLanguages(
  languages: LanguageCatalogItem[],
): PartitionedLanguages {
  const primary = languages
    .filter((language) => primaryOrder.has(language.code))
    .sort((a, b) => primaryOrder.get(a.code)! - primaryOrder.get(b.code)!);
  const other = languages
    .filter((language) => !primaryOrder.has(language.code))
    .sort((a, b) => a.name.localeCompare(b.name));

  return { primary, other };
}

function toggleId(selectedIds: string[], id: string): string[] {
  return selectedIds.includes(id)
    ? selectedIds.filter((selectedId) => selectedId !== id)
    : [...selectedIds, id];
}

function choiceStyle(selected: boolean): React.CSSProperties {
  return {
    display: "flex",
    alignItems: "center",
    gap: 9,
    minHeight: 44,
    padding: "8px 11px",
    border: `1px solid ${selected ? "var(--indigo)" : "var(--line-strong)"}`,
    borderRadius: 8,
    background: selected ? "var(--indigo-tint)" : "var(--surface)",
    color: selected ? "var(--indigo-700)" : "var(--ink)",
    fontSize: 13.5,
    fontWeight: selected ? 700 : 600,
    cursor: "pointer",
  };
}

function checkStyle(selected: boolean): React.CSSProperties {
  return {
    width: 18,
    height: 18,
    margin: 0,
    accentColor: "var(--indigo)",
    flexShrink: 0,
    opacity: selected ? 1 : 0.78,
  };
}

export function LanguageSelector({
  languages,
  selectedIds,
  onChange,
  isLoading = false,
  isError = false,
}: LanguageSelectorProps) {
  const { primary, other } = React.useMemo(
    () => partitionLanguages(languages),
    [languages],
  );
  const [otherOpen, setOtherOpen] = React.useState(false);
  const [search, setSearch] = React.useState("");
  const rootRef = React.useRef<HTMLDivElement>(null);
  const searchRef = React.useRef<HTMLInputElement>(null);
  const triggerRef = React.useRef<HTMLButtonElement>(null);
  const otherId = React.useId();

  const selectedOther = other.filter((language) =>
    selectedIds.includes(language.id),
  );
  const filteredOther = other.filter((language) =>
    language.name
      .toLocaleLowerCase()
      .includes(search.trim().toLocaleLowerCase()),
  );

  React.useEffect(() => {
    if (!otherOpen) return;
    searchRef.current?.focus();

    function closeOnOutsidePointer(event: PointerEvent) {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOtherOpen(false);
        setSearch("");
      }
    }

    document.addEventListener("pointerdown", closeOnOutsidePointer);
    return () =>
      document.removeEventListener("pointerdown", closeOnOutsidePointer);
  }, [otherOpen]);

  function updateSelection(id: string) {
    onChange(toggleId(selectedIds, id));
  }

  if (isLoading) {
    return <p className="faint language-selector-state">Loading languages…</p>;
  }

  if (isError) {
    return (
      <p className="faint language-selector-state">
        Could not load languages. Refresh and try again.
      </p>
    );
  }

  if (languages.length === 0) {
    return (
      <p className="faint language-selector-state">
        No languages in the catalogue yet. Seed reference data, then refresh.
      </p>
    );
  }

  return (
    <div ref={rootRef} className="language-selector">
      <div role="group" aria-label="Primary languages">
        <span className="language-selector-label">Primary languages</span>
        <div className="language-selector-options">
          {primary.map((language) => {
            const selected = selectedIds.includes(language.id);
            return (
              <label key={language.id} style={choiceStyle(selected)}>
                <input
                  type="checkbox"
                  aria-label={language.name}
                  checked={selected}
                  onChange={() => updateSelection(language.id)}
                  style={checkStyle(selected)}
                />
                <span>{language.name}</span>
              </label>
            );
          })}
        </div>
      </div>

      {selectedOther.length > 0 ? (
        <div
          className="language-selector-selected"
          aria-label="Selected other languages"
        >
          {selectedOther.map((language) => (
            <span className="language-selector-selected-item" key={language.id}>
              {language.name}
              <button
                type="button"
                aria-label={`Remove ${language.name}`}
                onClick={() => updateSelection(language.id)}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      ) : null}

      <div className="language-selector-other">
        <button
          ref={triggerRef}
          type="button"
          className="language-selector-other-trigger"
          aria-expanded={otherOpen}
          aria-controls={otherId}
          onClick={() => {
            setOtherOpen((open) => !open);
            setSearch("");
          }}
        >
          Other languages
          {selectedOther.length > 0
            ? ` (${selectedOther.length} selected)`
            : ""}
        </button>
        {otherOpen ? (
          <div
            id={otherId}
            role="group"
            aria-label="Other languages"
            className="language-selector-other-panel"
            onKeyDown={(event) => {
              if (event.key === "Escape") {
                event.preventDefault();
                setOtherOpen(false);
                setSearch("");
                triggerRef.current?.focus();
              }
            }}
          >
            <label className="language-selector-search-label">
              <span>Search other languages</span>
              <input
                ref={searchRef}
                type="search"
                role="searchbox"
                aria-label="Search other languages"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Type a language"
              />
            </label>
            <div className="language-selector-options language-selector-other-options">
              {filteredOther.map((language) => {
                const selected = selectedIds.includes(language.id);
                return (
                  <label key={language.id} style={choiceStyle(selected)}>
                    <input
                      type="checkbox"
                      aria-label={language.name}
                      checked={selected}
                      onChange={() => updateSelection(language.id)}
                      style={checkStyle(selected)}
                    />
                    <span>{language.name}</span>
                  </label>
                );
              })}
            </div>
            {filteredOther.length === 0 ? (
              <p className="faint language-selector-no-results">
                No matching languages.
              </p>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
