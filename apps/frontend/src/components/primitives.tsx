"use client";

/**
 * Shared SIMS primitives — faithful port of the prototype's components.jsx.
 * Avatar, Badge, RatingDots, GenderTag, Stat, ProgressBar, Toggle, Field.
 * Leans on the design classes already defined in globals.css.
 */
import * as React from "react";
import Image from "next/image";

// Deterministic avatar hue from name (monochrome slate, lightness varies)
function hueFor(name: string) {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) % 360;
  return h;
}

export function Avatar({
  name,
  size = 38,
  square = false,
  src,
  tone,
}: {
  name: string;
  size?: number;
  square?: boolean;
  src?: string;
  /** "brand" pins the brand accent colour instead of the per-name hue — used
   * for brand/hero avatars (signed-in user chip, profile hero) per the design. */
  tone?: "brand";
}) {
  const safe = name || "?";
  const initials = safe
    .split(" ")
    .map((w) => w[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();
  // Fall back to initials only for the current failed photo URL.
  const [failedSrc, setFailedSrc] = React.useState<string | null>(null);
  const failed = !!src && failedSrc === src;
  const h = hueFor(safe);
  const l = 0.46 + ((h % 100) / 100) * 0.12;
  const bg =
    tone === "brand" ? "var(--brand)" : `oklch(${l.toFixed(3)} 0.03 262)`;
  return (
    <div
      className={"avatar" + (square ? " sq" : "")}
      style={{
        width: size,
        height: size,
        fontSize: size * 0.38,
        background: bg,
        color: tone === "brand" ? "var(--brand-ink)" : undefined,
      }}
    >
      {src && !failed ? (
        <Image
          src={src}
          alt={name || ""}
          height={size}
          unoptimized
          width={size}
          onError={() => setFailedSrc(src ?? null)}
          style={{ width: "100%", height: "100%", objectFit: "cover" }}
        />
      ) : (
        initials
      )}
    </div>
  );
}

export type BadgeKind =
  | "gray"
  | "indigo"
  | "ok"
  | "warn"
  | "danger"
  | "keep"
  | "rotate"
  | "newin"
  | "discont";

export function Badge({
  children,
  kind = "gray",
  dot,
  style,
}: {
  children: React.ReactNode;
  kind?: BadgeKind;
  dot?: string;
  style?: React.CSSProperties;
}) {
  return (
    <span className={"badge " + kind} style={style}>
      {dot && <span className="badge-dot" style={{ background: dot }} />}
      {children}
    </span>
  );
}

export function RatingDots({
  value,
  max = 5,
}: {
  value: number;
  max?: number;
}) {
  return (
    <span className="rating" title={value + " / " + max}>
      {Array.from({ length: max }, (_, i) => (
        <i key={i} className={i < value ? "on" : ""} />
      ))}
    </span>
  );
}

export function GenderTag({ g }: { g: string | null | undefined }) {
  if (!g) return null;
  return (
    <span
      style={{
        fontSize: 11,
        fontWeight: 700,
        color: "var(--ink-mute)",
        background: "var(--paper-2)",
        border: "1px solid var(--line)",
        borderRadius: 5,
        padding: "0px 6px",
      }}
    >
      {g}
    </span>
  );
}

export function Stat({
  label,
  value,
  sub,
  trend,
  accent,
}: {
  label: string;
  value: React.ReactNode;
  sub?: string;
  trend?: string;
  accent?: string;
}) {
  return (
    <div className="card card-pad" style={{ flex: 1, minWidth: 0 }}>
      <div className="muted" style={{ fontSize: 13, fontWeight: 600 }}>
        {label}
      </div>
      <div
        className="row"
        style={{ alignItems: "baseline", gap: 8, marginTop: 8 }}
      >
        <span className="stat-num" style={accent ? { color: accent } : {}}>
          {value}
        </span>
        {trend && (
          <span style={{ fontSize: 12.5, fontWeight: 700, color: "var(--ok)" }}>
            {trend}
          </span>
        )}
      </div>
      {sub && (
        <div className="faint" style={{ fontSize: 12.5, marginTop: 4 }}>
          {sub}
        </div>
      )}
    </div>
  );
}

export function ProgressBar({
  value,
  max,
  color,
}: {
  value: number;
  max: number;
  color?: string;
}) {
  const pct = Math.min(100, Math.round((value / (max || 1)) * 100));
  return (
    <div className="progress">
      <i style={{ width: pct + "%", background: color || "var(--indigo)" }} />
    </div>
  );
}

export function Toggle({
  on,
  onChange,
}: {
  on: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <button
      type="button"
      onClick={() => onChange(!on)}
      style={{
        width: 40,
        height: 23,
        borderRadius: 20,
        border: "none",
        background: on ? "var(--indigo)" : "var(--line-strong)",
        position: "relative",
        transition: "background .18s",
        flexShrink: 0,
        cursor: "pointer",
      }}
    >
      <span
        style={{
          position: "absolute",
          top: 2.5,
          left: on ? 20 : 2.5,
          width: 18,
          height: 18,
          borderRadius: "50%",
          background: "white",
          transition: "left .18s",
          boxShadow: "var(--shadow-sm)",
        }}
      />
    </button>
  );
}

export function Field({
  label,
  children,
  hint,
}: {
  label: string;
  children: React.ReactNode;
  hint?: string;
}) {
  return (
    <label className="col" style={{ gap: 6 }}>
      <span
        style={{ fontSize: 12.5, fontWeight: 700, color: "var(--ink-soft)" }}
      >
        {label}
      </span>
      {children}
      {hint && (
        <span className="faint" style={{ fontSize: 11.5 }}>
          {hint}
        </span>
      )}
    </label>
  );
}

export const inputStyle: React.CSSProperties = {
  border: "1px solid var(--line-strong)",
  borderRadius: 9,
  padding: "9px 12px",
  fontSize: 14,
  color: "var(--ink)",
  background: "var(--surface)",
  outline: "none",
  width: "100%",
};

/** Rotation-action metadata — the only place colour carries meaning. */
export const ACTION_META: Record<
  string,
  { label: string; cls: BadgeKind; color: string; tint: string; line: string }
> = {
  KEEP: {
    label: "Keep",
    cls: "keep",
    color: "var(--keep)",
    tint: "var(--keep-tint)",
    line: "var(--keep-line)",
  },
  ROTATE: {
    label: "Rotate",
    cls: "rotate",
    color: "var(--rotate)",
    tint: "var(--rotate-tint)",
    line: "var(--rotate-line)",
  },
  NEW: {
    label: "New",
    cls: "newin",
    color: "var(--newin)",
    tint: "var(--newin-tint)",
    line: "var(--newin-line)",
  },
  DISCONTINUE: {
    label: "Discontinue",
    cls: "discont",
    color: "var(--discont)",
    tint: "var(--discont-tint)",
    line: "var(--discont-line)",
  },
};

export const ACTION_ORDER = ["KEEP", "ROTATE", "NEW", "DISCONTINUE"] as const;

export function fullName(
  first: string | null | undefined,
  last: string | null | undefined,
  middle?: string | null | undefined,
): string {
  return [first, middle, last].filter(Boolean).join(" ") || "Unknown";
}

/** Map the seva role enum to the labels used on the ground. */
const ROLE_LABELS: Record<string, string> = {
  SEVADAR: "Sevadar",
  HEAD_SEVADAR: "Head Sevadar",
  SECOND_INCHARGE: "Second Incharge",
  RELIEF_SEVADAR: "Relief Sevadar",
  ASSISTANT_SECRETARY: "Assistant Secretary",
  TREASURER: "Treasurer",
  CONVENOR: "Convenor",
  SECRETARY: "Secretary",
  NATIONAL_TREASURER: "National Treasurer",
  CHAIRMAN: "Chairman",
  REPRESENTATIVE: "Representative",
  THIRD_INCHARGE: "Third Incharge",
  SECONDARY: "Secondary",
  SECONDARY_BEFORE: "Secondary (Before)",
  SECONDARY_AFTER: "Secondary (After)",
};

export function roleLabel(role: string | null | undefined): string {
  if (!role) return "—";
  return ROLE_LABELS[role] ?? role;
}

/** True for leadership roles worth highlighting in a list. */
export function isLeadRole(role: string | null | undefined): boolean {
  return (
    role === "HEAD_SEVADAR" ||
    role === "SECOND_INCHARGE" ||
    role === "THIRD_INCHARGE"
  );
}
