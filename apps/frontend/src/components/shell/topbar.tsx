"use client";

/**
 * Topbar — centre switcher (wired to the live /centres API), global search,
 * notifications + settings. Faithful port of the prototype's topbar markup.
 */
import * as React from "react";
import Link from "next/link";
import { Icon } from "@/components/icon";
import { useCentre } from "@/components/centre-context";

export function Topbar({ onMenu }: { onMenu?: () => void }) {
  const { centres, centre, setCentre } = useCentre();
  const [open, setOpen] = React.useState(false);
  const switcherRef = React.useRef<HTMLDivElement>(null);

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
            <span>{centre?.name ?? "Select centre"}</span>
            <small>
              {centre ? `${centre.state} · ${centre.code}` : "loading…"}
            </small>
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
              {centres.map((c) => {
                const selected = centre?.id === c.id;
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
                      <span className="faint" style={{ fontSize: 11.5 }}>
                        {c.state} · {c.code}
                      </span>
                    </span>
                    {selected && (
                      <span style={{ color: "var(--indigo)" }}>
                        <Icon name="check" style={{ width: 17, height: 17 }} />
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </>
        )}
      </div>

      <div className="searchbar">
        <Icon name="search" />
        <input
          placeholder={`Search sevadars, sangat, events in ${centre?.name ?? "…"}…`}
        />
        <span className="kbd">⌘K</span>
      </div>
      <div style={{ flex: 1 }} />
      <button className="icon-btn" aria-label="Notifications">
        <Icon name="bell" />
      </button>
      <Link className="icon-btn" href="/settings" aria-label="Settings">
        <Icon name="settings" />
      </Link>
    </header>
  );
}
