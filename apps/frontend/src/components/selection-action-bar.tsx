"use client";

import type { ReactNode } from "react";

export function SelectionActionBar({
  count,
  onClear,
  children,
}: {
  count: number;
  onClear: () => void;
  children: ReactNode;
}) {
  return (
    <div
      className="card card-pad"
      role="region"
      aria-label="Selected record actions"
      style={{
        display: "flex",
        alignItems: "center",
        gap: 10,
        flexWrap: "wrap",
        marginBottom: 12,
        background: "var(--surface-raised)",
      }}
    >
      <strong style={{ fontSize: 13 }}>{count} selected</strong>
      <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
        {children}
      </div>
      <button
        type="button"
        className="btn btn-ghost btn-sm"
        onClick={onClear}
        style={{ marginLeft: "auto" }}
      >
        Clear selection
      </button>
    </div>
  );
}
