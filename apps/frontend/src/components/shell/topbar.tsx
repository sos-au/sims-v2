"use client";

/**
 * Topbar — centre switcher (wired to the live /centres API), global search,
 * notifications + settings. Faithful port of the prototype's topbar markup.
 */
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { useReviewCount } from "@/lib/attendance-review-api";
import {
  SEARCH_ENTITY_TYPES,
  useIdentifierSearch,
  type SearchEntityType,
} from "@/lib/identifier-search-api";
import type { IdentifierSearchResult } from "@/lib/api-types";

function resultHref(item: IdentifierSearchResult): string | null {
  if (!item.entity_uuid) return null;
  if (item.entity_type === "sangat") return `/sangat/${item.entity_uuid}`;
  if (item.entity_type === "sevadar") return `/sevadars/${item.entity_uuid}`;
  return null;
}

function resultTypeLabel(entityType: string): string {
  return entityType === "sevadar" ? "Sevadar" : "Sangat";
}

function isMacPlatform(): boolean {
  if (typeof navigator === "undefined") return false;
  return /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
}

function isMobileViewport(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(max-width: 860px)").matches
  );
}

function subscribeToPlatform() {
  return () => {};
}

export function Topbar({ onMenu }: { onMenu?: () => void }) {
  const { centres, centre, isAllCentres, setCentre, setAllCentres } =
    useCentre();
  const router = useRouter();
  const { can, canInCentre, isQrOnly, isTourOnly } = useCurrentUser();
  const limitedWorkspace = isQrOnly || isTourOnly;
  const isApprover = !isQrOnly && can("attendance.approve");
  const waiting = useReviewCount(isApprover).data ?? 0;
  const [open, setOpen] = React.useState(false);
  const [search, setSearch] = React.useState("");
  const [debouncedSearch, setDebouncedSearch] = React.useState("");
  const [searchOpen, setSearchOpen] = React.useState(false);
  const [highlightedIndex, setHighlightedIndex] = React.useState(0);
  const switcherRef = React.useRef<HTMLDivElement>(null);
  const searchRef = React.useRef<HTMLDivElement>(null);
  const searchInputRef = React.useRef<HTMLInputElement>(null);
  const isMac = React.useSyncExternalStore(
    subscribeToPlatform,
    isMacPlatform,
    () => false,
  );

  const searchEntityTypes = React.useMemo(
    () =>
      SEARCH_ENTITY_TYPES.filter((entityType): entityType is SearchEntityType =>
        canInCentre(
          entityType === "sangat" ? "sangat.read" : "sevadar.read",
          centre?.id,
        ),
      ),
    [canInCentre, centre?.id],
  );
  const centreLabel = isAllCentres ? "All" : (centre?.name ?? "Select centre");
  const searchPlaceholder = isAllCentres
    ? "Select a centre to search…"
    : `Search people or references in ${centre?.name ?? "…"}…`;
  const searchQuery = searchOpen ? debouncedSearch : "";
  const {
    items,
    truncated,
    isLoading: isSearchLoading,
    isError: isSearchError,
  } = useIdentifierSearch(centre?.id ?? null, searchQuery, searchEntityTypes);
  const searchResults = React.useMemo(
    () => items.filter((item) => !!item.display_name),
    [items],
  );
  const selectedSearchIndex = Math.min(
    highlightedIndex,
    Math.max(searchResults.length - 1, 0),
  );
  const showSearchResults = searchOpen && search.trim().length >= 2;
  const shortcutLabel = isMac ? "⌘K" : "Ctrl K";

  React.useEffect(() => {
    if (!open) return;

    function closeOnOutsidePointer(event: PointerEvent) {
      if (!switcherRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    }

    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }

    document.addEventListener("pointerdown", closeOnOutsidePointer);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOnOutsidePointer);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [open]);

  React.useEffect(() => {
    const timeout = window.setTimeout(
      () => setDebouncedSearch(search.trim()),
      250,
    );
    return () => window.clearTimeout(timeout);
  }, [search]);

  React.useEffect(() => {
    function openSearch(event: KeyboardEvent) {
      if (limitedWorkspace || isMobileViewport()) return;
      const modifierPressed = isMac ? event.metaKey : event.ctrlKey;
      if (modifierPressed && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setSearchOpen(true);
        searchInputRef.current?.focus();
      }
    }

    document.addEventListener("keydown", openSearch);
    return () => document.removeEventListener("keydown", openSearch);
  }, [isMac, limitedWorkspace]);

  React.useEffect(() => {
    if (!searchOpen) return;

    function closeOnOutsidePointer(event: PointerEvent) {
      if (!searchRef.current?.contains(event.target as Node)) {
        setSearchOpen(false);
      }
    }

    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setSearchOpen(false);
        searchInputRef.current?.blur();
      }
    }

    document.addEventListener("pointerdown", closeOnOutsidePointer);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOnOutsidePointer);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [searchOpen]);

  function selectSearchResult(item: IdentifierSearchResult) {
    const href = resultHref(item);
    if (!href) return;
    setSearchOpen(false);
    setSearch("");
    setDebouncedSearch("");
    router.push(href);
  }

  function handleSearchKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" && searchResults.length > 0) {
      event.preventDefault();
      setHighlightedIndex((index) =>
        Math.min(index + 1, searchResults.length - 1),
      );
    }
    if (event.key === "ArrowUp" && searchResults.length > 0) {
      event.preventDefault();
      setHighlightedIndex((index) => Math.max(index - 1, 0));
    }
    if (event.key === "Enter" && searchResults[selectedSearchIndex]) {
      event.preventDefault();
      selectSearchResult(searchResults[selectedSearchIndex]);
    }
  }

  return (
    <header className="topbar">
      {/* mobile drawer toggle (hidden on desktop via CSS) */}
      <button
        className="icon-btn mobile-menu-btn"
        onClick={onMenu}
        aria-label="Open menu"
      >
        <svg
          width="20"
          height="20"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
        >
          <line x1="3" y1="6" x2="21" y2="6" />
          <line x1="3" y1="12" x2="21" y2="12" />
          <line x1="3" y1="18" x2="21" y2="18" />
        </svg>
      </button>
      {/* centre switcher */}
      {!limitedWorkspace && (
        <div ref={switcherRef} style={{ position: "relative" }}>
          <button
            className="centre-switch"
            type="button"
            aria-expanded={open}
            aria-haspopup="menu"
            onClick={() => setOpen((o) => !o)}
          >
            <span className="centre-dot" />
            <span className="city">
              <span>{centreLabel}</span>
            </span>
            <Icon name="chevDown" />
          </button>
          {open && (
            <>
              <div
                aria-hidden="true"
                style={{ position: "fixed", inset: 0, zIndex: 40 }}
                onClick={() => setOpen(false)}
              />
              <div
                className="fade-in card"
                role="menu"
                style={{
                  position: "absolute",
                  top: 48,
                  left: 0,
                  width: 300,
                  zIndex: 50,
                  boxShadow: "var(--shadow-lg)",
                  padding: 7,
                  maxHeight: "70vh",
                  overflowY: "auto",
                }}
              >
                <div
                  className="nav-label"
                  style={{ color: "var(--ink-mute)", padding: "6px 10px 4px" }}
                >
                  Switch centre
                </div>
                <button
                  className="row"
                  type="button"
                  role="menuitem"
                  style={{
                    width: "100%",
                    gap: 11,
                    padding: "9px 10px",
                    borderRadius: 9,
                    border: "none",
                    background: isAllCentres
                      ? "var(--indigo-tint2)"
                      : "transparent",
                    textAlign: "left",
                    cursor: "pointer",
                  }}
                  onClick={() => {
                    setAllCentres();
                    setOpen(false);
                  }}
                >
                  <span
                    style={{
                      width: 32,
                      height: 32,
                      borderRadius: 8,
                      background: isAllCentres
                        ? "var(--indigo)"
                        : "var(--paper-2)",
                      color: isAllCentres ? "white" : "var(--ink-soft)",
                      display: "grid",
                      placeItems: "center",
                      fontWeight: 800,
                      fontSize: 13,
                    }}
                  >
                    *
                  </span>
                  <span className="grow" style={{ flex: 1, minWidth: 0 }}>
                    <span
                      style={{
                        display: "block",
                        fontWeight: 700,
                        fontSize: 13.5,
                        color: "var(--ink)",
                      }}
                    >
                      All
                    </span>
                    <span
                      style={{
                        display: "block",
                        fontSize: 12,
                        color: "var(--ink-mute)",
                      }}
                    >
                      Data from every centre you can access
                    </span>
                  </span>
                  {isAllCentres && (
                    <span style={{ color: "var(--indigo)" }}>
                      <Icon name="check" style={{ width: 17, height: 17 }} />
                    </span>
                  )}
                </button>
                {centres.map((c) => {
                  const selected = !isAllCentres && centre?.id === c.id;
                  return (
                    <button
                      key={c.id}
                      className="row"
                      type="button"
                      role="menuitem"
                      style={{
                        width: "100%",
                        gap: 11,
                        padding: "9px 10px",
                        borderRadius: 9,
                        border: "none",
                        background: selected
                          ? "var(--indigo-tint2)"
                          : "transparent",
                        textAlign: "left",
                        cursor: "pointer",
                      }}
                      onClick={() => {
                        setCentre(c);
                        setOpen(false);
                      }}
                    >
                      <span
                        style={{
                          width: 32,
                          height: 32,
                          borderRadius: 8,
                          background: selected
                            ? "var(--indigo)"
                            : "var(--paper-2)",
                          color: selected ? "white" : "var(--ink-soft)",
                          display: "grid",
                          placeItems: "center",
                          fontWeight: 800,
                          fontSize: 13,
                        }}
                      >
                        {c.name[0]}
                      </span>
                      <span className="grow" style={{ flex: 1, minWidth: 0 }}>
                        <span
                          style={{
                            display: "block",
                            fontWeight: 700,
                            fontSize: 13.5,
                            color: "var(--ink)",
                          }}
                        >
                          {c.name}
                        </span>
                      </span>
                      {selected && (
                        <span style={{ color: "var(--indigo)" }}>
                          <Icon
                            name="check"
                            style={{ width: 17, height: 17 }}
                          />
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            </>
          )}
        </div>
      )}

      {!limitedWorkspace && (
        <div ref={searchRef} className="topbar-search">
          <div className="searchbar">
            <Icon name="search" />
            <input
              ref={searchInputRef}
              value={search}
              role="combobox"
              aria-label="Search centre records"
              aria-autocomplete="list"
              maxLength={100}
              aria-expanded={showSearchResults}
              aria-controls={
                showSearchResults ? "topbar-search-results" : undefined
              }
              aria-activedescendant={
                showSearchResults && searchResults[selectedSearchIndex]
                  ? `topbar-search-result-${selectedSearchIndex}`
                  : undefined
              }
              placeholder={searchPlaceholder}
              disabled={isAllCentres}
              onChange={(event) => {
                setSearch(event.target.value);
                setHighlightedIndex(0);
              }}
              onFocus={() => {
                setSearchOpen(true);
                setHighlightedIndex(0);
              }}
              onKeyDown={handleSearchKeyDown}
            />
            <span className="kbd" aria-hidden="true">
              {shortcutLabel}
            </span>
          </div>
          {showSearchResults && (
            <div
              id="topbar-search-results"
              className="topbar-search-results"
              role="listbox"
              aria-label="Search results"
            >
              {isSearchLoading && (
                <div className="topbar-search-status">Searching…</div>
              )}
              {!isSearchLoading &&
                searchResults.length > 0 &&
                searchResults.map((item, index) => (
                  <button
                    id={`topbar-search-result-${index}`}
                    key={`${item.entity_type}-${item.entity_uuid}`}
                    className="topbar-search-result"
                    type="button"
                    role="option"
                    aria-selected={selectedSearchIndex === index}
                    data-highlighted={selectedSearchIndex === index}
                    onMouseEnter={() => setHighlightedIndex(index)}
                    onClick={() => selectSearchResult(item)}
                  >
                    <span className="topbar-search-result-icon">
                      <Icon
                        name={
                          item.entity_type === "sevadar" ? "user" : "sangat"
                        }
                      />
                    </span>
                    <span className="topbar-search-result-copy">
                      <strong>{item.display_name}</strong>
                      <span>
                        {resultTypeLabel(item.entity_type)}
                        {item.human_ref
                          ? ` · ${item.human_ref}`
                          : item.matched_identifier
                            ? ` · ${item.matched_identifier}`
                            : ""}
                      </span>
                    </span>
                  </button>
                ))}
              {!isSearchLoading && searchResults.length === 0 && (
                <div className="topbar-search-status">
                  {isSearchError
                    ? "Search unavailable. Try again."
                    : "No matching people or references."}
                </div>
              )}
              {!isSearchLoading && searchResults.length > 0 && truncated && (
                <div className="topbar-search-status">
                  Refine search for more matches.
                </div>
              )}
            </div>
          )}
        </div>
      )}
      <div style={{ flex: 1 }} />
      {!limitedWorkspace && (
        <>
          {isApprover ? (
            <Link
              className="icon-btn"
              href="/attendance/approvals"
              aria-label={
                waiting > 0
                  ? `Attendance approvals, ${waiting} waiting`
                  : "Attendance approvals"
              }
            >
              <Icon name="bell" />
              {waiting > 0 && (
                <span className="icon-btn-count" aria-hidden="true">
                  {waiting}
                </span>
              )}
            </Link>
          ) : (
            <button className="icon-btn" aria-label="Notifications">
              <Icon name="bell" />
            </button>
          )}
          <Link className="icon-btn" href="/settings" aria-label="Settings">
            <Icon name="settings" />
          </Link>
        </>
      )}
    </header>
  );
}
