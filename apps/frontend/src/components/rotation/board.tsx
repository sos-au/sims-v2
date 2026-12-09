"use client";

/**
 * Rotation board (kanban), table, and split views — faithful ports of the
 * prototype's Kanban / TableView / SplitView. The ⋯ move menu and the table
 * finalise checkbox call the live mutations; moving a card optimistically
 * updates the summary counts.
 */
import {
  RecordsTable as SimsRecordsTable,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { Icon } from "@/components/icon";
import { ConfirmDialog } from "@/components/feedback/confirm-dialog";
import { normalizeApiError } from "@/lib/api-error";
import { feedback } from "@/lib/feedback";
import { useCentre } from "@/components/centre-context";
import {
  Avatar,
  Badge,
  GenderTag,
  RatingDots,
  ACTION_META,
  ACTION_ORDER,
  fullName,
} from "@/components/primitives";
import { fileUrl } from "@/lib/api";
import {
  useFinaliseProposal,
  useRemoveProposal,
  useUpdateProposal,
} from "@/lib/rotation-api";
import { useSevaAreaOptions } from "@/lib/areas-api";
import type {
  RotationAction,
  RotationProposal,
  SevaRole,
} from "@/lib/api-types";

const M = ACTION_META;

/**
 * Sevadar-profile link with a context-aware back button (mirrors the waitlist pattern).
 * `backHref` is the full rotation-board path INCLUDING the current layout/filter query
 * (e.g. `/rotation/{cycleId}?view=table`) so "back" restores the exact view the sevadar
 * was clicked from, not just the cycle at its default board layout.
 */
function sevadarProfileHref(backHref: string, sevadarId: string) {
  return `/sevadars/${sevadarId}?from=${encodeURIComponent(backHref)}&fromLabel=Rotation`;
}

/**
 * Continuous seva since the sevadar's last break, derived from attendance
 * (rotation board only). Returns e.g. "3y 5m · since Nov 2023", or null when
 * there's no attendance history.
 */
const SEVA_TENURE_HELP =
  'Continuous seva since their last break — from seva assignment history (a break = a skipped rotation cycle, ~1 year with no active seva). Records begin ~2018, so longer-serving sevadars may show "since 2018".';

function sevaParts(p: RotationProposal): { dur: string; since: string } | null {
  if (p.seva_continuous_months == null || !p.seva_since) return null;
  const y = Math.floor(p.seva_continuous_months / 12);
  const dur = y >= 1 ? `${y}y` : "<1y";
  const since = p.seva_since.slice(0, 4);
  return { dur, since };
}

/** Faint one-liner used on kanban cards (which have no columns). */
function SevaTenure({ p }: { p: RotationProposal }) {
  const t = sevaParts(p);
  if (!t) return null;
  return (
    <div
      className="faint"
      style={{
        fontSize: 11,
        whiteSpace: "nowrap",
        overflow: "hidden",
        textOverflow: "ellipsis",
      }}
      title={SEVA_TENURE_HELP}
    >
      {p.seva_on_break ? (
        <span style={{ color: "var(--warn, #b26a00)" }}>
          on break · last stint {t.dur} · since {t.since}
        </span>
      ) : (
        <>
          continuous seva {t.dur} · since {t.since}
        </>
      )}
    </div>
  );
}

/** Dedicated table-column cell: duration on top, "since …" beneath. */
function SevaTenureCell({ p }: { p: RotationProposal }) {
  const t = sevaParts(p);
  if (p.from_waitlist || !t) return <span className="faint">—</span>;
  return (
    <div style={{ lineHeight: 1.3 }} title={SEVA_TENURE_HELP}>
      <div
        style={{
          fontWeight: 700,
          fontSize: 12.5,
          color: p.seva_on_break ? "var(--warn, #b26a00)" : "var(--ink)",
          whiteSpace: "nowrap",
        }}
      >
        {t.dur}
        {p.seva_on_break ? " · on break" : ""}
      </div>
      <div className="faint" style={{ fontSize: 11, whiteSpace: "nowrap" }}>
        since {t.since}
      </div>
    </div>
  );
}

/**
 * Inline seva-area picker shown when a proposal's action is ROTATE — lets the
 * planner choose which sub-area the sevadar rotates into. Options are the
 * flattened leaf seva-areas of the cycle's category; the change PUTs
 * `proposed_seva_area_id`. Styled to match the M.ROTATE tint used nearby.
 */
function RotatePicker({
  p,
  cycleId,
  category = "Satsang",
}: {
  p: RotationProposal;
  cycleId: string;
  category?: string;
}) {
  const { centreId } = useCentre();
  const options = useSevaAreaOptions(category, centreId);
  const update = useUpdateProposal(cycleId);
  const meta = M[p.action] ?? M.ROTATE;
  return (
    <select
      value={p.proposed_seva_area_id ?? ""}
      onClick={(e) => e.stopPropagation()}
      onChange={(e) => {
        e.stopPropagation();
        update.mutate({
          id: p.id,
          body: { proposed_seva_area_id: e.target.value || null },
        });
      }}
      style={{
        fontSize: 11,
        padding: "2px 6px",
        borderRadius: 7,
        border: "1px solid " + meta.line,
        background: meta.tint,
        color: meta.color,
        maxWidth: "100%",
        cursor: "pointer",
        outline: "none",
      }}
    >
      <option value="">Choose area…</option>
      {options.map((o) => (
        <option
          key={o.id}
          value={o.id}
          style={{ color: "var(--ink)", background: "var(--surface)" }}
        >
          {o.name}
        </option>
      ))}
    </select>
  );
}

const ROLE_OPTIONS: { value: SevaRole; label: string }[] = [
  { value: "SEVADAR", label: "Sevadar" },
  { value: "HEAD_SEVADAR", label: "Head Sevadar" },
  { value: "SECOND_INCHARGE", label: "Second Incharge" },
  { value: "RELIEF_SEVADAR", label: "Relief Sevadar" },
  { value: "ASSISTANT_SECRETARY", label: "Assistant Secretary" },
  { value: "TREASURER", label: "Treasurer" },
  { value: "CONVENOR", label: "Convenor" },
  { value: "SECRETARY", label: "Secretary" },
  { value: "NATIONAL_TREASURER", label: "National Treasurer" },
  { value: "CHAIRMAN", label: "Chairman" },
  { value: "REPRESENTATIVE", label: "Representative" },
  { value: "THIRD_INCHARGE", label: "Third Incharge" },
  { value: "SECONDARY", label: "Secondary" },
  { value: "SECONDARY_BEFORE", label: "Secondary (Before)" },
  { value: "SECONDARY_AFTER", label: "Secondary (After)" },
];

// Seniority order keeps leadership at the top without changing rotation allocation.
const ROLE_RANK: Record<string, number> = {
  HEAD_SEVADAR: 0,
  SECOND_INCHARGE: 1,
  THIRD_INCHARGE: 2,
  CONVENOR: 3,
  SECRETARY: 4,
  ASSISTANT_SECRETARY: 5,
  NATIONAL_TREASURER: 6,
  TREASURER: 7,
  CHAIRMAN: 8,
  REPRESENTATIVE: 9,
  RELIEF_SEVADAR: 10,
  SEVADAR: 11,
  SECONDARY: 12,
  SECONDARY_BEFORE: 13,
  SECONDARY_AFTER: 14,
};
const roleRank = (p: RotationProposal) =>
  ROLE_RANK[p.proposed_role ?? p.role ?? ""] ?? 4;

/** Role picker — sets proposed_role; shows the sevadar's current role until changed. */
export function RoleSelect({
  p,
  cycleId,
  full,
}: {
  p: RotationProposal;
  cycleId: string;
  full?: boolean;
}) {
  const update = useUpdateProposal(cycleId);
  const value = p.proposed_role ?? p.role ?? "";
  const changed = !!p.proposed_role && p.proposed_role !== p.role;
  return (
    <select
      value={value}
      onClick={(e) => e.stopPropagation()}
      onChange={(e) => {
        e.stopPropagation();
        update.mutate({
          id: p.id,
          body: {
            proposed_role: e.target.value ? (e.target.value as SevaRole) : null,
          },
        });
      }}
      style={{
        fontSize: full ? 13.5 : 11,
        height: full ? 40 : undefined,
        width: full ? "100%" : undefined,
        padding: full ? "0 11px" : "2px 6px",
        borderRadius: full ? 10 : 7,
        border: "1px solid " + (changed ? "var(--indigo)" : "var(--line)"),
        background: changed ? "var(--indigo-tint2)" : "var(--surface)",
        color: "var(--ink)",
        maxWidth: "100%",
        cursor: "pointer",
        outline: "none",
      }}
    >
      <option value="">Role…</option>
      {ROLE_OPTIONS.map((o) => (
        <option
          key={o.value}
          value={o.value}
          style={{ color: "var(--ink)", background: "var(--surface)" }}
        >
          {o.label}
        </option>
      ))}
    </select>
  );
}

/** Action picker — sets the proposal's action (Keep/Rotate/New/Discontinue)
 *  inline, coloured by the current action. Replaces the table's row-click
 *  pop-up so the decision is made right in the row, like the area/role pickers. */
function ActionSelect({
  p,
  cycleId,
}: {
  p: RotationProposal;
  cycleId: string;
}) {
  const update = useUpdateProposal(cycleId);
  const meta = M[p.action] ?? M.KEEP;
  return (
    <select
      value={p.action}
      onClick={(e) => e.stopPropagation()}
      onChange={(e) => {
        e.stopPropagation();
        update.mutate({
          id: p.id,
          body: { action: e.target.value as RotationAction },
        });
      }}
      style={{
        fontSize: 11.5,
        fontWeight: 700,
        padding: "3px 8px",
        borderRadius: 7,
        border: "1px solid " + meta.line,
        background: meta.tint,
        color: meta.color,
        cursor: "pointer",
        outline: "none",
      }}
    >
      {ACTION_ORDER.map((a) => (
        <option
          key={a}
          value={a}
          style={{ color: "var(--ink)", background: "var(--surface)" }}
        >
          {M[a].label}
        </option>
      ))}
    </select>
  );
}

interface ViewProps {
  proposals: RotationProposal[];
  cycleId: string;
  /** Rotation-board path (with the current layout/filter query) to return to from a
   * sevadar's profile — defaults to the bare cycle path if not supplied. */
  backHref?: string;
  onOpen: (p: RotationProposal) => void;
  /** Opens the waitlist-intake modal (Kanban's NEW column "Bring in from waitlist" chip). */
  onBringInWaitlist?: () => void;
}

/* ---------------- KANBAN ---------------- */
export function Kanban({
  proposals,
  cycleId,
  backHref,
  onOpen,
  onBringInWaitlist,
}: ViewProps) {
  const back = backHref ?? `/rotation/${cycleId}`;
  return (
    <div
      style={{
        overflowX: "auto",
        WebkitOverflowScrolling: "touch",
        paddingBottom: 4,
      }}
    >
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(4, minmax(280px, 1fr))",
          gap: 14,
          alignItems: "start",
          minWidth: 1120,
        }}
      >
        {ACTION_ORDER.map((a) => {
          const items = proposals.filter((p) => p.action === a);
          return (
            <div
              key={a}
              style={{
                background: "var(--paper-2)",
                borderRadius: 14,
                border: "1px solid var(--line)",
                minHeight: 200,
              }}
            >
              <div
                className="row"
                style={{
                  gap: 8,
                  padding: "12px 14px",
                  borderBottom: "2px solid " + M[a].color,
                  position: "sticky",
                  top: 0,
                  background: "var(--paper-2)",
                  borderRadius: "14px 14px 0 0",
                  zIndex: 1,
                }}
              >
                <span
                  className="badge-dot"
                  style={{ background: M[a].color, width: 9, height: 9 }}
                />
                <span
                  style={{
                    fontWeight: 800,
                    fontSize: 13.5,
                    color: "var(--ink)",
                  }}
                >
                  {M[a].label}
                </span>
                <span
                  className="tnum"
                  style={{
                    marginLeft: "auto",
                    fontWeight: 700,
                    fontSize: 13,
                    color: "var(--ink-mute)",
                    background: "var(--surface)",
                    borderRadius: 20,
                    padding: "1px 9px",
                    border: "1px solid var(--line)",
                  }}
                >
                  {items.length}
                </span>
              </div>
              <div className="col" style={{ gap: 9, padding: 10 }}>
                {items.map((p) => (
                  <KanbanCard
                    key={p.id}
                    p={p}
                    cycleId={cycleId}
                    backHref={back}
                    onOpen={onOpen}
                  />
                ))}
                {items.length === 0 && (
                  <div
                    className="faint"
                    style={{
                      fontSize: 12.5,
                      textAlign: "center",
                      padding: "20px 0",
                    }}
                  >
                    No sevadars
                  </div>
                )}
                {a === "NEW" && onBringInWaitlist && (
                  <button
                    className="chip"
                    style={{
                      borderStyle: "dashed",
                      justifyContent: "center",
                      padding: "9px",
                    }}
                    onClick={onBringInWaitlist}
                  >
                    <Icon name="plus" /> Bring in from waitlist
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function KanbanCard({
  p,
  cycleId,
  backHref,
  onOpen,
}: {
  p: RotationProposal;
  cycleId: string;
  backHref: string;
  onOpen: (p: RotationProposal) => void;
}) {
  const [menu, setMenu] = React.useState(false);
  const [removeOpen, setRemoveOpen] = React.useState(false);
  const update = useUpdateProposal(cycleId);
  const remove = useRemoveProposal(cycleId);
  const name = fullName(p.first_name, p.last_name);
  const finalised = p.status === "CONFIRMED";
  const fb = p.feedback;

  const move = (a: RotationAction) => {
    update.mutate({ id: p.id, body: { action: a } });
    setMenu(false);
  };

  const removeFromRotation = () => {
    setMenu(false);
    setRemoveOpen(true);
  };

  async function confirmRemove() {
    try {
      await remove.mutateAsync(p.id);
      feedback.success(`${name} removed from this rotation`);
      setRemoveOpen(false);
    } catch (error: unknown) {
      throw normalizeApiError(error, {
        title: "Could not remove person",
        description: "Try again.",
      });
    }
  }

  return (
    <SimsSurface
      className="card"
      style={{
        padding: "11px 12px",
        boxShadow: "var(--shadow-sm)",
        borderTop: "2px solid " + M[p.action].color,
        cursor: "pointer",
        position: "relative",
      }}
      onClick={() => onOpen(p)}
    >
      <div className="row" style={{ gap: 9, marginBottom: 9 }}>
        {p.sevadar_id ? (
          <Link
            href={sevadarProfileHref(backHref, p.sevadar_id)}
            onClick={(e) => e.stopPropagation()}
            title="Open sevadar profile"
            style={{ flexShrink: 0 }}
          >
            <Avatar name={name} size={30} src={fileUrl(p.photo_url)} />
          </Link>
        ) : (
          <Avatar name={name} size={30} src={fileUrl(p.photo_url)} />
        )}
        <div className="grow" style={{ flex: 1, minWidth: 0 }}>
          <div className="row" style={{ gap: 6, minWidth: 0 }}>
            {p.sevadar_id ? (
              <Link
                href={sevadarProfileHref(backHref, p.sevadar_id)}
                onClick={(e) => e.stopPropagation()}
                title="Open sevadar profile"
                style={{
                  fontWeight: 700,
                  fontSize: 13,
                  color: "var(--ink)",
                  whiteSpace: "nowrap",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  minWidth: 0,
                  textDecoration: "underline",
                  textDecorationColor: "var(--line)",
                  textUnderlineOffset: 2,
                }}
              >
                {name}
              </Link>
            ) : (
              <span
                style={{
                  fontWeight: 700,
                  fontSize: 13,
                  color: "var(--ink)",
                  whiteSpace: "nowrap",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  minWidth: 0,
                }}
              >
                {name}
              </span>
            )}
            <span style={{ flexShrink: 0 }}>
              <GenderTag g={p.gender} />
            </span>
          </div>
          <div
            className="faint"
            style={{
              fontSize: 11,
              whiteSpace: "nowrap",
              overflow: "hidden",
              textOverflow: "ellipsis",
            }}
          >
            {p.since_year ? "since " + p.since_year : "new"}
            {p.from_waitlist && " · from waitlist"}
            {p.from_waitlist
              ? (p.age ? " · " + p.age + " yrs" : "") +
                (p.suburb ? " · " + p.suburb : "")
              : " · " + p.attendance_12m + " Sundays (12m)"}
          </div>
          {!p.from_waitlist && <SevaTenure p={p} />}
        </div>
        <button
          className="icon-btn"
          style={{ width: 26, height: 26 }}
          onClick={(e) => {
            e.stopPropagation();
            setMenu((m) => !m);
          }}
        >
          <Icon name="dots" style={{ width: 16, height: 16 }} />
        </button>
        {menu && (
          <>
            <div
              style={{ position: "fixed", inset: 0, zIndex: 4 }}
              onClick={(e) => {
                e.stopPropagation();
                setMenu(false);
              }}
            />
            <div
              onClick={(e) => e.stopPropagation()}
              style={{
                position: "absolute",
                right: 8,
                top: 38,
                zIndex: 5,
                background: "var(--surface)",
                border: "1px solid var(--line-strong)",
                borderRadius: 10,
                boxShadow: "var(--shadow-lg)",
                padding: 5,
                width: 160,
              }}
            >
              <div
                className="faint"
                style={{
                  fontSize: 10.5,
                  fontWeight: 700,
                  padding: "4px 8px",
                  textTransform: "uppercase",
                }}
              >
                Move to
              </div>
              {ACTION_ORDER.map((a) => (
                <button
                  key={a}
                  className="nav-item"
                  style={{
                    color: "var(--ink)",
                    padding: "7px 8px",
                    fontSize: 13,
                  }}
                  onClick={() => move(a)}
                >
                  <span
                    className="badge-dot"
                    style={{ background: M[a].color, width: 8, height: 8 }}
                  />
                  {M[a].label}
                  {p.action === a && (
                    <span
                      style={{ marginLeft: "auto", color: "var(--indigo)" }}
                    >
                      <Icon name="check" style={{ width: 14, height: 14 }} />
                    </span>
                  )}
                </button>
              ))}
              {p.from_waitlist && (
                <>
                  <div
                    style={{
                      height: 1,
                      background: "var(--line-soft)",
                      margin: "4px 2px",
                    }}
                  />
                  <button
                    className="nav-item"
                    style={{
                      color: "var(--discont)",
                      padding: "7px 8px",
                      fontSize: 13,
                    }}
                    onClick={removeFromRotation}
                  >
                    <Icon name="x" style={{ width: 14, height: 14 }} />
                    Remove from rotation
                  </button>
                </>
              )}
            </div>
          </>
        )}
      </div>

      {/* current area (the proposed area is shown + editable in the picker below) */}
      {p.current_area?.area && (
        <div
          className="row"
          style={{
            gap: 6,
            fontSize: 11.5,
            marginBottom: fb ? 9 : 0,
            flexWrap: "wrap",
          }}
        >
          <span
            className="chip"
            style={{
              padding: "2px 7px",
              fontSize: 11,
              background: "var(--surface-2)",
            }}
          >
            {p.current_area.area}
          </span>
        </div>
      )}

      {/* rotate / new-from-waitlist — allocate a seva area */}
      {(p.action === "ROTATE" || p.action === "NEW") && (
        <div className="row" style={{ gap: 6, marginBottom: fb ? 9 : 0 }}>
          <Icon
            name="arrowRight"
            style={{
              width: 13,
              height: 13,
              color: (M[p.action] ?? M.ROTATE).color,
              flexShrink: 0,
            }}
          />
          <RotatePicker p={p} cycleId={cycleId} />
        </div>
      )}

      {/* role */}
      <div
        className="row"
        style={{ gap: 6, alignItems: "center", marginBottom: fb ? 9 : 0 }}
      >
        <span className="faint" style={{ fontSize: 11, flexShrink: 0 }}>
          Role
        </span>
        <RoleSelect p={p} cycleId={cycleId} />
      </div>

      {/* feedback footer */}
      {fb && fb.count > 0 ? (
        <div
          className="row"
          style={{
            gap: 8,
            paddingTop: 8,
            borderTop: "1px solid var(--line-soft)",
          }}
        >
          {fb.avg_rating != null && (
            <RatingDots value={Math.round(fb.avg_rating)} />
          )}
          <span
            className="tnum"
            style={{
              fontSize: 11.5,
              fontWeight: 700,
              color: "var(--ink-soft)",
            }}
          >
            {fb.avg_rating != null ? fb.avg_rating.toFixed(1) : "—"}
          </span>
          {fb.can_attend_wednesday && (
            <span
              title="Available Wednesday"
              className="badge gray"
              style={{ padding: "1px 6px", fontSize: 10.5 }}
            >
              Wed
            </span>
          )}
          {fb.comments?.length ? (
            <span
              style={{ cursor: "help", display: "inline-flex" }}
              title={"Lead comments:\n\n" + fb.comments.join("\n\n")}
              aria-label="has lead comments"
            >
              <Icon
                name="comment"
                style={{ width: 14, height: 14, opacity: 0.6 }}
              />
            </span>
          ) : null}
          <span style={{ marginLeft: "auto" }}>
            {finalised ? (
              <span style={{ color: "var(--ok)" }} title="Finalised">
                <Icon name="checkCircle" style={{ width: 16, height: 16 }} />
              </span>
            ) : (
              <span className="faint" title="Open">
                <Icon name="clock" style={{ width: 15, height: 15 }} />
              </span>
            )}
          </span>
        </div>
      ) : (
        <div
          className="row"
          style={{
            gap: 6,
            paddingTop: 8,
            borderTop: "1px solid var(--line-soft)",
          }}
        >
          <span
            className="faint"
            style={{
              fontSize: 11.5,
              flex: 1,
              minWidth: 0,
              whiteSpace: "nowrap",
              overflow: "hidden",
              textOverflow: "ellipsis",
            }}
            title={
              p.from_waitlist && p.caller_comments.length
                ? p.caller_comments.join("\n\n")
                : undefined
            }
          >
            {p.from_waitlist
              ? p.caller_comments.length
                ? p.caller_comments[0]
                : "No caller comments"
              : "Awaiting lead feedback"}
          </span>
          <span style={{ marginLeft: "auto" }}>
            {finalised ? (
              <span style={{ color: "var(--ok)" }}>
                <Icon name="checkCircle" style={{ width: 16, height: 16 }} />
              </span>
            ) : null}
          </span>
        </div>
      )}
      <ConfirmDialog
        open={removeOpen}
        onOpenChange={setRemoveOpen}
        title="Remove from this rotation?"
        description={`${name} will stay on the waitlist and can be brought in again later.`}
        confirmLabel="Remove from rotation"
        destructive
        pending={remove.isPending}
        onConfirm={confirmRemove}
      />
    </SimsSurface>
  );
}

/* ---------------- TABLE ---------------- */
export function TableView({
  proposals,
  cycleId,
  backHref,
  area,
}: ViewProps & { area?: string }) {
  const back = backHref ?? `/rotation/${cycleId}`;
  const finalise = useFinaliseProposal(cycleId);
  const remove = useRemoveProposal(cycleId);
  const [removeTarget, setRemoveTarget] =
    React.useState<RotationProposal | null>(null);

  async function confirmTableRemove() {
    if (!removeTarget) return;
    const name = fullName(removeTarget.first_name, removeTarget.last_name);
    try {
      await remove.mutateAsync(removeTarget.id);
      feedback.success(`${name} removed from this rotation`);
      setRemoveTarget(null);
    } catch (error: unknown) {
      throw normalizeApiError(error, {
        title: "Could not remove person",
        description: "Try again.",
      });
    }
  }
  const [sevaSort, setSevaSort] = React.useState<"none" | "desc" | "asc">(
    "none",
  );
  const byName = (a: RotationProposal, b: RotationProposal) =>
    fullName(a.first_name, a.last_name).localeCompare(
      fullName(b.first_name, b.last_name),
    );
  // Tenure value as DISPLAYED in the column (waitlist rows show "—", so they sort last).
  const sevaVal = (p: RotationProposal) =>
    p.from_waitlist || p.seva_continuous_months == null
      ? null
      : p.seva_continuous_months;
  // Is this proposal's new team being allocated to the currently selected area?
  const matchesSelectedArea = (p: RotationProposal) =>
    !!area &&
    area !== "All areas" &&
    (p.proposed_area?.area === area || p.proposed_area?.sub_area === area);
  // Default: role seniority (Head -> 2IC -> Coordinator -> Sevadar) then name.
  // Click the "Continuous seva" header to sort by tenure (months); blanks sort last.
  // Waitlist/"New" arrivals always sort after the existing team — e.g. filtering
  // Cleaning + New shows Cleaning's sevadars first, then arrivals already
  // allocated to Cleaning next, then everyone else's new arrivals last.
  //
  // Row ORDER is frozen once computed and only recomputed when the filtered set
  // of ids changes or sevaSort is toggled — not on every edit, and NOT live when
  // someone's area/role changes either. Otherwise picking a role, or assigning
  // an area, re-ranks them instantly and the row jumps mid-click, which is
  // disorienting while allocating a list. Re-sorting only happens on refresh
  // (reload, or a filter/sort change that intentionally re-derives the view).
  const sortedNow = [...proposals].sort((a, b) => {
    const aNew = a.action === "NEW" ? 1 : 0;
    const bNew = b.action === "NEW" ? 1 : 0;
    if (aNew !== bNew) return aNew - bNew;
    if (aNew && bNew) {
      const aMatches = matchesSelectedArea(a) ? 0 : 1;
      const bMatches = matchesSelectedArea(b) ? 0 : 1;
      if (aMatches !== bMatches) return aMatches - bMatches;
    }
    if (sevaSort !== "none") {
      const av = sevaVal(a);
      const bv = sevaVal(b);
      if (av == null && bv == null) return byName(a, b);
      if (av == null) return 1;
      if (bv == null) return -1;
      return (sevaSort === "desc" ? bv - av : av - bv) || byName(a, b);
    }
    return roleRank(a) - roleRank(b) || byName(a, b);
  });
  const cacheKey =
    proposals
      .map((p) => p.id)
      .sort()
      .join(",") +
    "|" +
    sevaSort +
    "|" +
    (area ?? "");
  const [frozenOrder, setFrozenOrder] = React.useState<{
    key: string;
    ids: string[];
  } | null>(null);
  // Adjusting state during render (React-sanctioned pattern): recompute the
  // frozen order only when the cache key actually changes, not on every edit.
  if (!frozenOrder || frozenOrder.key !== cacheKey) {
    setFrozenOrder({ key: cacheKey, ids: sortedNow.map((p) => p.id) });
  }
  const orderedIds =
    frozenOrder && frozenOrder.key === cacheKey
      ? frozenOrder.ids
      : sortedNow.map((p) => p.id);
  const byId = new Map(proposals.map((p) => [p.id, p]));
  const rows = orderedIds
    .map((id) => byId.get(id))
    .filter((p): p is RotationProposal => !!p);
  return (
    <SimsSurface className="card rotation-board" style={{ overflow: "hidden" }}>
      <div style={{ overflowX: "auto", WebkitOverflowScrolling: "touch" }}>
        <SimsRecordsTable className="tbl" style={{ minWidth: 1100 }}>
          <thead>
            <tr>
              <th>Sevadar</th>
              <th
                onClick={() =>
                  setSevaSort((s) =>
                    s === "none" ? "desc" : s === "desc" ? "asc" : "none",
                  )
                }
                style={{
                  cursor: "pointer",
                  userSelect: "none",
                  whiteSpace: "nowrap",
                }}
                title="Click to sort by continuous seva (longest first → shortest → default)"
              >
                Continuous seva{" "}
                {sevaSort === "desc" ? "▼" : sevaSort === "asc" ? "▲" : "⇅"}
              </th>
              <th>Current area</th>
              <th>Proposed</th>
              <th>New area</th>
              <th>Role</th>
              <th>Lead feedback</th>
              <th>Continue?</th>
              <th style={{ textAlign: "center" }}>Final</th>
              <th style={{ width: 36 }}></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((p) => {
              const name = fullName(p.first_name, p.last_name);
              const fb = p.feedback;
              const removeFromRotation = () => setRemoveTarget(p);
              const finalised = p.status === "CONFIRMED";
              return (
                <tr key={p.id}>
                  <td>
                    {p.sevadar_id ? (
                      <Link
                        href={sevadarProfileHref(back, p.sevadar_id)}
                        className="row"
                        style={{ gap: 9, color: "inherit" }}
                        title="Open sevadar profile"
                      >
                        <Avatar
                          name={name}
                          size={30}
                          src={fileUrl(p.photo_url)}
                        />
                        <div>
                          <div className="row" style={{ gap: 6 }}>
                            <b
                              style={{
                                color: "var(--ink)",
                                textDecoration: "underline",
                                textDecorationColor: "var(--line)",
                                textUnderlineOffset: 2,
                              }}
                            >
                              {name}
                            </b>
                            <GenderTag g={p.gender} />
                          </div>
                          <div className="faint" style={{ fontSize: 11.5 }}>
                            {p.since_year ? "since " + p.since_year : "new"}
                            {p.from_waitlist
                              ? (p.age ? " · " + p.age + " yrs" : "") +
                                (p.suburb ? " · " + p.suburb : "")
                              : " · " + p.attendance_12m + " Sundays (12m)"}
                          </div>
                        </div>
                      </Link>
                    ) : (
                      <div className="row" style={{ gap: 9 }}>
                        <Avatar
                          name={name}
                          size={30}
                          src={fileUrl(p.photo_url)}
                        />
                        <div>
                          <div className="row" style={{ gap: 6 }}>
                            <b style={{ color: "var(--ink)" }}>{name}</b>
                            <GenderTag g={p.gender} />
                          </div>
                          <div className="faint" style={{ fontSize: 11.5 }}>
                            {p.since_year ? "since " + p.since_year : "new"}
                            {p.from_waitlist
                              ? (p.age ? " · " + p.age + " yrs" : "") +
                                (p.suburb ? " · " + p.suburb : "")
                              : " · " + p.attendance_12m + " Sundays (12m)"}
                          </div>
                        </div>
                      </div>
                    )}
                  </td>
                  <td>
                    <SevaTenureCell p={p} />
                  </td>
                  <td>
                    {p.current_area?.area ?? <span className="faint">—</span>}
                  </td>
                  <td>
                    <ActionSelect p={p} cycleId={cycleId} />
                  </td>
                  <td>
                    {p.action === "ROTATE" || p.action === "NEW" ? (
                      <RotatePicker p={p} cycleId={cycleId} />
                    ) : (
                      (p.proposed_area?.area ?? (
                        <span className="faint">—</span>
                      ))
                    )}
                  </td>
                  <td>
                    <RoleSelect p={p} cycleId={cycleId} />
                  </td>
                  <td>
                    {fb && fb.count > 0 && fb.avg_rating != null ? (
                      <div
                        className="row"
                        style={{
                          gap: 7,
                          cursor: fb.comments?.length ? "help" : "default",
                        }}
                        title={
                          fb.comments?.length
                            ? "Lead comments:\n\n" + fb.comments.join("\n\n")
                            : undefined
                        }
                      >
                        <RatingDots value={Math.round(fb.avg_rating)} />
                        <span className="tnum faint" style={{ fontSize: 12 }}>
                          {fb.avg_rating.toFixed(1)}
                        </span>
                        {fb.comments?.length ? (
                          <Icon
                            name="comment"
                            style={{ width: 14, height: 14, opacity: 0.6 }}
                            aria-label="has lead comments"
                          />
                        ) : null}
                      </div>
                    ) : p.from_waitlist && p.caller_comments.length ? (
                      <span
                        className="faint"
                        style={{
                          fontSize: 12,
                          display: "block",
                          maxWidth: 240,
                          whiteSpace: "nowrap",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                        }}
                        title={p.caller_comments.join("\n\n")}
                      >
                        {p.caller_comments[0]}
                      </span>
                    ) : (
                      <span className="faint" style={{ fontSize: 12.5 }}>
                        {p.from_waitlist ? "No caller comments" : "Awaiting"}
                      </span>
                    )}
                  </td>
                  <td>
                    {fb && fb.wants_to_continue != null ? (
                      fb.wants_to_continue ? (
                        <Badge kind="ok">Yes</Badge>
                      ) : (
                        <Badge kind="danger">No</Badge>
                      )
                    ) : (
                      <span className="faint">—</span>
                    )}
                  </td>
                  <td style={{ textAlign: "center" }}>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        finalise.mutate(p.id);
                      }}
                      style={{
                        background: "none",
                        border: "none",
                        cursor: "pointer",
                      }}
                    >
                      <span
                        style={{
                          color: finalised ? "var(--ok)" : "var(--line-strong)",
                        }}
                      >
                        <Icon
                          name="checkCircle"
                          style={{ width: 20, height: 20 }}
                        />
                      </span>
                    </button>
                  </td>
                  <td style={{ textAlign: "center" }}>
                    {p.from_waitlist && (
                      <button
                        className="icon-btn"
                        title="Remove from rotation"
                        style={{
                          width: 26,
                          height: 26,
                          color: "var(--discont)",
                        }}
                        onClick={(e) => {
                          e.stopPropagation();
                          removeFromRotation();
                        }}
                      >
                        <Icon name="x" style={{ width: 14, height: 14 }} />
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </SimsRecordsTable>
      </div>
      <ConfirmDialog
        open={removeTarget !== null}
        onOpenChange={(open) => {
          if (!open) setRemoveTarget(null);
        }}
        title="Remove from this rotation?"
        description={
          removeTarget
            ? `${fullName(removeTarget.first_name, removeTarget.last_name)} will stay on the waitlist and can be brought in again later.`
            : ""
        }
        confirmLabel="Remove from rotation"
        destructive
        pending={remove.isPending}
        onConfirm={confirmTableRemove}
      />
    </SimsSurface>
  );
}

/* ---------------- SPLIT ---------------- */
export function SplitView({
  proposals,
  cycleId,
  backHref,
  onOpen,
  areaNames,
}: ViewProps & { areaNames: string[] }) {
  const back = backHref ?? `/rotation/${cycleId}`;
  return (
    <SimsSurface
      className="card rotation-board-split"
      style={{ overflow: "hidden" }}
    >
      <div
        className="row"
        style={{
          background: "var(--surface-2)",
          borderBottom: "1px solid var(--line)",
          fontWeight: 700,
          fontSize: 12,
          textTransform: "uppercase",
          letterSpacing: ".5px",
          color: "var(--ink-mute)",
        }}
      >
        <div style={{ flex: 1, padding: "12px 18px" }}>Current team</div>
        <div style={{ width: 1, background: "var(--line)" }} />
        <div style={{ flex: 1, padding: "12px 18px" }}>New team (proposed)</div>
      </div>
      {areaNames.map((ar) => {
        const cur = proposals.filter((p) => p.current_area?.area === ar);
        const next = proposals.filter(
          (p) => p.proposed_area?.area === ar && p.action !== "DISCONTINUE",
        );
        if (!cur.length && !next.length) return null;
        return (
          <div key={ar} style={{ borderBottom: "1px solid var(--line)" }}>
            <div
              style={{
                padding: "8px 18px",
                background: "var(--indigo-tint2)",
                fontWeight: 700,
                fontSize: 12.5,
                color: "var(--indigo-700)",
              }}
            >
              {ar} ·{" "}
              <span className="faint">
                {cur.length} → {next.length}
              </span>
            </div>
            <div className="row" style={{ alignItems: "stretch" }}>
              <div
                style={{
                  flex: 1,
                  padding: 10,
                  display: "flex",
                  flexDirection: "column",
                  gap: 7,
                }}
              >
                {cur.map((p) => (
                  <MiniCard
                    key={p.id}
                    p={p}
                    backHref={back}
                    onOpen={onOpen}
                    side="cur"
                  />
                ))}
                {!cur.length && (
                  <div className="faint" style={{ fontSize: 12, padding: 8 }}>
                    —
                  </div>
                )}
              </div>
              <div style={{ width: 1, background: "var(--line)" }} />
              <div
                style={{
                  flex: 1,
                  padding: 10,
                  display: "flex",
                  flexDirection: "column",
                  gap: 7,
                }}
              >
                {next.map((p) => (
                  <MiniCard
                    key={p.id}
                    p={p}
                    backHref={back}
                    onOpen={onOpen}
                    side="new"
                  />
                ))}
                {!next.length && (
                  <div className="faint" style={{ fontSize: 12, padding: 8 }}>
                    —
                  </div>
                )}
              </div>
            </div>
          </div>
        );
      })}
    </SimsSurface>
  );
}

function MiniCard({
  p,
  backHref,
  onOpen,
  side,
}: {
  p: RotationProposal;
  backHref: string;
  onOpen: (p: RotationProposal) => void;
  side: "cur" | "new";
}) {
  const name = fullName(p.first_name, p.last_name);
  const show =
    side === "new"
      ? p.action === "NEW" || p.action === "ROTATE"
      : p.action === "ROTATE" || p.action === "DISCONTINUE";
  return (
    <div
      onClick={() => onOpen(p)}
      className="row"
      style={{
        gap: 8,
        padding: "7px 9px",
        borderRadius: 9,
        background: "var(--surface)",
        border: "1px solid var(--line)",
        borderTop: "2px solid " + M[p.action].color,
        cursor: "pointer",
      }}
    >
      {p.sevadar_id ? (
        <Link
          href={sevadarProfileHref(backHref, p.sevadar_id)}
          onClick={(e) => e.stopPropagation()}
          title="Open sevadar profile"
          style={{ flexShrink: 0 }}
        >
          <Avatar name={name} size={26} src={fileUrl(p.photo_url)} />
        </Link>
      ) : (
        <Avatar name={name} size={26} src={fileUrl(p.photo_url)} />
      )}
      {p.sevadar_id ? (
        <Link
          href={sevadarProfileHref(backHref, p.sevadar_id)}
          onClick={(e) => e.stopPropagation()}
          title="Open sevadar profile"
          className="grow"
          style={{
            flex: 1,
            fontWeight: 600,
            fontSize: 12.5,
            color: "var(--ink)",
            whiteSpace: "nowrap",
            overflow: "hidden",
            textOverflow: "ellipsis",
            minWidth: 0,
            textDecoration: "underline",
            textDecorationColor: "var(--line)",
            textUnderlineOffset: 2,
          }}
        >
          {name}
        </Link>
      ) : (
        <span
          className="grow"
          style={{
            flex: 1,
            fontWeight: 600,
            fontSize: 12.5,
            color: "var(--ink)",
            whiteSpace: "nowrap",
            overflow: "hidden",
            textOverflow: "ellipsis",
            minWidth: 0,
          }}
        >
          {name}
        </span>
      )}
      {show && <Badge kind={M[p.action].cls}>{M[p.action].label}</Badge>}
    </div>
  );
}
