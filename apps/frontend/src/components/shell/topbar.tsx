"use client";

/**
 * Topbar — centre switcher (wired to the live /centres API), global search,
 * notifications + settings. Faithful port of the prototype's topbar markup.
 */
import * as React from "react";
import Button from "@mui/material/Button";
import ButtonBase from "@mui/material/ButtonBase";
import IconButton from "@mui/material/IconButton";
import InputBase from "@mui/material/InputBase";
import ListItemText from "@mui/material/ListItemText";
import ListSubheader from "@mui/material/ListSubheader";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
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

export function Topbar({
  onMenu,
  mobileOpen = false,
}: {
  onMenu?: () => void;
  mobileOpen?: boolean;
}) {
  const { centres, centre, isAllCentres, setCentre, setAllCentres } =
    useCentre();
  const router = useRouter();
  const { can, canInCentre, isQrOnly, isTourOnly } = useCurrentUser();
  const limitedWorkspace = isQrOnly || isTourOnly;
  const isApprover = !isQrOnly && can("attendance.approve");
  const waiting = useReviewCount(isApprover).data ?? 0;
  const [centreAnchor, setCentreAnchor] =
    React.useState<HTMLButtonElement | null>(null);
  const [search, setSearch] = React.useState("");
  const [debouncedSearch, setDebouncedSearch] = React.useState("");
  const [searchOpen, setSearchOpen] = React.useState(false);
  const [highlightedIndex, setHighlightedIndex] = React.useState(0);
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
    <Paper component="header" elevation={0} square className="topbar">
      {/* mobile drawer toggle (hidden on desktop via CSS) */}
      <IconButton
        className="icon-btn mobile-menu-btn"
        onClick={onMenu}
        aria-label={mobileOpen ? "Close menu" : "Open menu"}
        aria-expanded={mobileOpen}
        aria-controls="sims-primary-sidebar"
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
      </IconButton>
      {!limitedWorkspace && (
        <>
          <Button
            className="centre-switch"
            variant="outlined"
            aria-expanded={Boolean(centreAnchor)}
            aria-haspopup="menu"
            aria-controls={centreAnchor ? "centre-menu" : undefined}
            onClick={(event) => setCentreAnchor(event.currentTarget)}
            endIcon={<Icon name="chevDown" />}
          >
            <span className="centre-dot" />
            <span className="city">{centreLabel}</span>
          </Button>
          <Menu
            anchorEl={centreAnchor}
            open={Boolean(centreAnchor)}
            onClose={() => setCentreAnchor(null)}
            slotProps={{
              list: {
                id: "centre-menu",
                "aria-label": "Switch centre",
                dense: true,
              },
              paper: {
                sx: {
                  mt: 0.5,
                  minWidth: 220,
                  maxWidth: "calc(100vw - 32px)",
                  maxHeight: "70vh",
                },
              },
            }}
          >
            <ListSubheader disableSticky>Switch centre</ListSubheader>
            <MenuItem
              selected={isAllCentres}
              onClick={() => {
                setAllCentres();
                setCentreAnchor(null);
              }}
            >
              <ListItemText
                primary="All"
                secondary="Data from every centre you can access"
              />
              {isAllCentres && <Icon name="check" width={16} height={16} />}
            </MenuItem>
            {centres.map((c) => {
              const selected = !isAllCentres && centre?.id === c.id;
              return (
                <MenuItem
                  key={c.id}
                  selected={selected}
                  onClick={() => {
                    setCentre(c);
                    setCentreAnchor(null);
                  }}
                >
                  <ListItemText primary={c.name} />
                  {selected && <Icon name="check" width={16} height={16} />}
                </MenuItem>
              );
            })}
          </Menu>
        </>
      )}

      {!limitedWorkspace && (
        <div ref={searchRef} className="topbar-search">
          <div className="searchbar">
            <Icon name="search" />
            <InputBase
              inputRef={searchInputRef}
              sx={{ flex: 1, minWidth: 0 }}
              value={search}
              slotProps={{
                input: {
                  role: "combobox",
                  "aria-label": "Search centre records",
                  "aria-autocomplete": "list",
                  maxLength: 100,
                  "aria-expanded": showSearchResults,
                  "aria-controls": showSearchResults
                    ? "topbar-search-results"
                    : undefined,
                  "aria-activedescendant":
                    showSearchResults && searchResults[selectedSearchIndex]
                      ? `topbar-search-result-${selectedSearchIndex}`
                      : undefined,
                },
              }}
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
                  <ButtonBase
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
                  </ButtonBase>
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
            <IconButton
              component={Link}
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
            </IconButton>
          ) : (
            <IconButton className="icon-btn" aria-label="Notifications">
              <Icon name="bell" />
            </IconButton>
          )}
          <IconButton
            component={Link}
            className="icon-btn"
            href="/settings"
            aria-label="Settings"
          >
            <Icon name="settings" />
          </IconButton>
        </>
      )}
    </Paper>
  );
}
