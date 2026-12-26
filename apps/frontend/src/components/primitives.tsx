"use client";

/**
 * Shared Material UI primitives. Keep SIMS' status colours and the existing
 * component contracts so forms and reports can use the same controls.
 */
import * as React from "react";
import Image from "next/image";
import MuiAvatar from "@mui/material/Avatar";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import FormControl from "@mui/material/FormControl";
import FormControlLabel from "@mui/material/FormControlLabel";
import LinearProgress from "@mui/material/LinearProgress";
import Paper from "@mui/material/Paper";
import Switch from "@mui/material/Switch";
import { sevaRoleLabels } from "@/lib/seva-roles";

// Keep initials distinguishable within the shared palette.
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
  const tint = 2 + (h % 16);
  const bg =
    tone === "brand"
      ? "var(--brand)"
      : `color-mix(in oklch, var(--ink-soft), var(--surface) ${tint}%)`;
  return (
    <MuiAvatar
      variant={square ? "rounded" : "circular"}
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
    </MuiAvatar>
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
    <Chip
      component="span"
      className={"badge " + kind}
      size="small"
      style={{ height: "auto", ...style }}
      slotProps={{
        label: {
          style: {
            display: "inline-flex",
            alignItems: "center",
            gap: 5,
            padding: 0,
          },
        },
      }}
      label={
        <>
          {dot && <span className="badge-dot" style={{ background: dot }} />}
          {children}
        </>
      }
    />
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
    <Chip
      component="span"
      label={g}
      variant="outlined"
      size="small"
      slotProps={{ label: { style: { padding: 0 } } }}
      style={{
        height: "auto",
        fontSize: 11,
        fontWeight: 700,
        color: "var(--ink-mute)",
        background: "var(--paper-2)",
        border: "1px solid var(--line)",
        borderRadius: 5,
        padding: "0px 6px",
      }}
    />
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
    <Paper
      elevation={0}
      className="card card-pad"
      style={{ flex: 1, minWidth: 0 }}
    >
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
    </Paper>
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
  const pct =
    max > 0 ? Math.max(0, Math.min(100, Math.round((value / max) * 100))) : 0;
  return (
    <LinearProgress
      className="progress"
      aria-label="Progress"
      variant="determinate"
      value={pct}
      sx={{
        "& .MuiLinearProgress-bar": {
          backgroundColor: color || "var(--indigo)",
        },
      }}
    />
  );
}

export function Toggle({
  on,
  onChange,
  label = "Toggle",
}: {
  on: boolean;
  onChange: (v: boolean) => void;
  label?: string;
}) {
  return (
    <Switch
      size="small"
      checked={on}
      onChange={(event) => onChange(event.target.checked)}
      slotProps={{ input: { "aria-label": label } }}
    />
  );
}

export function CheckboxField({
  label,
  checked,
  onChange,
  style,
}: {
  label: string;
  checked: boolean;
  onChange: (value: boolean) => void;
  style?: React.CSSProperties;
}) {
  return (
    <FormControlLabel
      control={
        <Checkbox
          size="small"
          checked={checked}
          onChange={(e) => onChange(e.target.checked)}
        />
      }
      label={label}
      style={{
        margin: 0,
        position: "relative",
        border: "1px solid " + (checked ? "var(--indigo-tint)" : "var(--line)"),
        borderRadius: 10,
        background: checked ? "var(--indigo-tint2)" : "var(--surface)",
        ...style,
      }}
    />
  );
}

export function Field({
  label,
  children,
  hint,
  required = false,
}: {
  label: string;
  children: React.ReactNode;
  hint?: string;
  required?: boolean;
}) {
  return (
    <FormControl
      component="label"
      className="col"
      required={required}
      style={{ gap: 6 }}
    >
      <span
        style={{ fontSize: 12.5, fontWeight: 700, color: "var(--ink-soft)" }}
      >
        {label}
        {required && (
          <>
            <span aria-hidden="true" style={{ color: "var(--danger)" }}>
              {" "}
              *
            </span>
            <span className="sr-only"> (required)</span>
          </>
        )}
      </span>
      {children}
      {hint && (
        <span className="faint" style={{ fontSize: 11.5 }}>
          {hint}
        </span>
      )}
    </FormControl>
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
const ROLE_LABELS: Readonly<Record<string, string>> = sevaRoleLabels;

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
