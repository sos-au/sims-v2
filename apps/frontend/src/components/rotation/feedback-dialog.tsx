"use client";

/**
 * Feedback panel — ported from the prototype's FeedbackPanel (which was a
 * slide-over Drawer) into a centered shadcn Dialog, per the no-drawers rule.
 *
 * Wired to the live API:
 *  - Coordinator decision buttons  -> PUT /proposals/{id} {action}
 *  - Finalise / undo               -> POST /proposals/{id}/finalise (toggle)
 *
 * The backend exposes only an AGGREGATE feedback summary on the proposal
 * (avg_rating, wants_to_continue, can_attend_wednesday, recommends_actions),
 * not the six individual criterion scores — so we render the aggregate and an
 * honest note where the per-criterion grid would be.
 */
import {
  ActionButton as SimsActionButton,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import { Icon } from "@/components/icon";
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
import { useFinaliseProposal, useUpdateProposal } from "@/lib/rotation-api";
import { useSevaAreaOptions } from "@/lib/areas-api";
import { RoleSelect } from "@/components/rotation/board";
import type { RotationAction, RotationProposal } from "@/lib/api-types";

export function FeedbackPanel({
  p,
  cycleId,
  onClose,
}: {
  p: RotationProposal;
  cycleId: string;
  onClose: () => void;
}) {
  const update = useUpdateProposal(cycleId);
  const finalise = useFinaliseProposal(cycleId);
  const { centreId } = useCentre();
  const areaOptions = useSevaAreaOptions("Satsang", centreId);
  const M = ACTION_META;
  const name = fullName(p.first_name, p.last_name);
  const fb = p.feedback;
  const finalised = p.status === "CONFIRMED";

  const setAction = (action: RotationAction) =>
    update.mutate({ id: p.id, body: { action } });

  return (
    <div
      style={{ display: "flex", flexDirection: "column", maxHeight: "88vh" }}
    >
      <div
        style={{
          background: "var(--surface-2)",
          color: "var(--ink)",
          borderBottom: "1px solid var(--line)",
          padding: "20px 26px",
          flexShrink: 0,
        }}
      >
        <div
          className="row"
          style={{ justifyContent: "space-between", marginBottom: 16 }}
        >
          <span
            style={{
              fontSize: 12.5,
              color: "var(--ink-soft)",
              fontWeight: 600,
            }}
          >
            Proposal
          </span>
          <div className="row" style={{ gap: 8 }}>
            {p.sevadar_id && (
              <a
                href={`/sevadars/${p.sevadar_id}`}
                target="_blank"
                rel="noopener noreferrer"
                className="btn btn-ghost btn-sm"
              >
                <Icon name="user" style={{ width: 14, height: 14 }} /> View
                profile
              </a>
            )}
            <button
              className="icon-btn"
              aria-label="Close proposal"
              onClick={onClose}
            >
              <Icon name="x" />
            </button>
          </div>
        </div>
        <div className="row" style={{ gap: 14 }}>
          <Avatar name={name} size={54} square />
          <div className="grow" style={{ flex: 1 }}>
            <div className="row" style={{ gap: 9 }}>
              <h2 style={{ fontSize: 20, fontWeight: 800, margin: 0 }}>
                {name}
              </h2>
              <GenderTag g={p.gender} />
            </div>
            <div
              style={{
                fontSize: 13,
                color: "var(--ink-soft)",
                marginTop: 4,
              }}
            >
              {p.current_area?.area ?? "New to roster"}
              {(p.action === "ROTATE" || p.action === "NEW") &&
              p.proposed_area?.area
                ? " → " + p.proposed_area.area
                : ""}
              {p.since_year ? " · since " + p.since_year : ""}
              {p.from_waitlist
                ? (p.age ? " · " + p.age + " yrs" : "") +
                  (p.suburb ? " · " + p.suburb : "")
                : " · " + p.attendance_12m + " Sundays (last 12m)"}
            </div>
          </div>
        </div>
      </div>

      <div style={{ flex: 1, overflowY: "auto", padding: "22px 26px 28px" }}>
        {/* coordinator decision */}
        <div style={{ marginBottom: 24 }}>
          <h3
            style={{
              fontSize: 13,
              fontWeight: 700,
              margin: "0 0 10px",
              color: "var(--ink-soft)",
            }}
          >
            Coordinator decision
          </h3>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(4, 1fr)",
              gap: 8,
            }}
          >
            {ACTION_ORDER.map((a) => {
              const on = p.action === a;
              return (
                <button
                  key={a}
                  onClick={() => setAction(a)}
                  style={{
                    padding: "11px 6px",
                    borderRadius: 11,
                    border: "1.5px solid " + (on ? M[a].color : "var(--line)"),
                    background: on ? M[a].tint : "var(--surface)",
                    cursor: "pointer",
                    textAlign: "center",
                  }}
                >
                  <span
                    className="badge-dot"
                    style={{
                      background: M[a].color,
                      width: 9,
                      height: 9,
                      display: "inline-block",
                      marginBottom: 5,
                    }}
                  />
                  <div
                    style={{
                      fontSize: 12.5,
                      fontWeight: 700,
                      color: on ? M[a].color : "var(--ink-soft)",
                    }}
                  >
                    {M[a].label}
                  </div>
                </button>
              );
            })}
          </div>

          {(p.action === "ROTATE" || p.action === "NEW") && (
            <div style={{ marginTop: 12 }}>
              <label
                style={{
                  display: "block",
                  fontSize: 12.5,
                  fontWeight: 700,
                  color: "var(--ink-soft)",
                  marginBottom: 6,
                }}
              >
                {p.action === "ROTATE"
                  ? "Rotate to seva area"
                  : "Allocate seva area"}
              </label>
              <select
                value={p.proposed_seva_area_id ?? ""}
                onChange={(e) =>
                  update.mutate({
                    id: p.id,
                    body: { proposed_seva_area_id: e.target.value || null },
                  })
                }
                style={{
                  width: "100%",
                  height: 40,
                  padding: "0 11px",
                  borderRadius: 10,
                  border: "1px solid var(--line)",
                  background: "var(--surface)",
                  fontSize: 13.5,
                  color: "var(--ink)",
                }}
              >
                <option value="">Choose area…</option>
                {areaOptions.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div style={{ marginTop: 12 }}>
            <label
              style={{
                display: "block",
                fontSize: 12.5,
                fontWeight: 700,
                color: "var(--ink-soft)",
                marginBottom: 6,
              }}
            >
              Role
            </label>
            <RoleSelect p={p} cycleId={cycleId} full />
          </div>
        </div>

        {/* team lead feedback */}
        {fb && fb.count > 0 ? (
          <div style={{ marginBottom: 8 }}>
            <div
              className="row"
              style={{ justifyContent: "space-between", marginBottom: 12 }}
            >
              <h3
                style={{
                  fontSize: 13,
                  fontWeight: 700,
                  margin: 0,
                  color: "var(--ink-soft)",
                }}
              >
                Team lead feedback
              </h3>
              <span className="faint" style={{ fontSize: 12 }}>
                {fb.count} form{fb.count > 1 ? "s" : ""} submitted
              </span>
            </div>

            {/* average */}
            <SimsSurface
              className="card"
              style={{ overflow: "hidden", marginBottom: 14 }}
            >
              <div
                className="row"
                style={{
                  justifyContent: "space-between",
                  padding: "13px 15px",
                  background: "var(--indigo-tint2)",
                }}
              >
                <span style={{ fontSize: 13, fontWeight: 700 }}>
                  Average rating
                </span>
                <div className="row" style={{ gap: 10 }}>
                  {fb.avg_rating != null && (
                    <RatingDots value={Math.round(fb.avg_rating)} />
                  )}
                  <span
                    className="tnum"
                    style={{
                      fontWeight: 800,
                      fontSize: 15,
                      color: "var(--indigo)",
                    }}
                  >
                    {fb.avg_rating != null ? fb.avg_rating.toFixed(1) : "—"}
                  </span>
                </div>
              </div>
              <div className="row" style={{ padding: "10px 15px" }}>
                <span className="faint" style={{ fontSize: 12 }}>
                  Per-criterion scores (Attendance, Punctuality, Follows
                  Instructions, Responsible, Team Player, Takes Initiative) are
                  captured on the area form; the API currently returns the
                  aggregate only.
                </span>
              </div>
            </SimsSurface>

            {/* yes/no cards */}
            <div
              className="row"
              style={{ gap: 10, marginBottom: 8, alignItems: "stretch" }}
            >
              <SimsSurface
                className="card card-pad grow"
                style={{ flex: 1, padding: "11px 14px" }}
              >
                <div
                  className="faint"
                  style={{ fontSize: 11.5, fontWeight: 700 }}
                >
                  WANTS TO CONTINUE
                </div>
                <div style={{ marginTop: 4 }}>
                  {fb.wants_to_continue == null ? (
                    <Badge kind="gray">—</Badge>
                  ) : fb.wants_to_continue ? (
                    <Badge kind="ok">
                      <Icon name="check" /> Yes
                    </Badge>
                  ) : (
                    <Badge kind="danger">
                      <Icon name="x" /> No
                    </Badge>
                  )}
                </div>
              </SimsSurface>
              <SimsSurface
                className="card card-pad grow"
                style={{ flex: 1, padding: "11px 14px" }}
              >
                <div
                  className="faint"
                  style={{ fontSize: 11.5, fontWeight: 700 }}
                >
                  WEDNESDAY
                </div>
                <div style={{ marginTop: 4 }}>
                  {fb.can_attend_wednesday == null ? (
                    <Badge kind="gray">—</Badge>
                  ) : fb.can_attend_wednesday ? (
                    <Badge kind="ok">Available</Badge>
                  ) : (
                    <Badge kind="gray">No</Badge>
                  )}
                </div>
              </SimsSurface>
              <SimsSurface
                className="card card-pad grow"
                style={{ flex: 1, padding: "11px 14px" }}
              >
                <div
                  className="faint"
                  style={{ fontSize: 11.5, fontWeight: 700 }}
                >
                  LEAD RECOMMENDS
                </div>
                <div style={{ marginTop: 4 }}>
                  {fb.recommends_actions.length ? (
                    <Badge kind={M[fb.recommends_actions[0]]?.cls ?? "gray"}>
                      {M[fb.recommends_actions[0]]?.label ??
                        fb.recommends_actions[0]}
                    </Badge>
                  ) : (
                    <Badge kind="gray">—</Badge>
                  )}
                </div>
              </SimsSurface>
            </div>

            {p.comments && (
              <SimsSurface
                className="card card-pad"
                style={{
                  padding: "13px 15px",
                  background: "var(--surface-2)",
                  marginTop: 14,
                }}
              >
                <div
                  className="faint"
                  style={{ fontSize: 11.5, fontWeight: 700, marginBottom: 6 }}
                >
                  COMMENTS
                </div>
                <p
                  style={{
                    margin: 0,
                    fontSize: 13.5,
                    lineHeight: 1.55,
                    color: "var(--ink-soft)",
                    fontStyle: "italic",
                  }}
                >
                  &ldquo;{p.comments}&rdquo;
                </p>
              </SimsSurface>
            )}
          </div>
        ) : p.from_waitlist && p.caller_comments.length ? (
          <SimsSurface className="card card-pad" style={{ marginBottom: 8 }}>
            <div
              className="faint"
              style={{ fontSize: 11.5, fontWeight: 700, marginBottom: 10 }}
            >
              CALLER COMMENTS
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {p.caller_comments.map((c, i) => (
                <p
                  key={i}
                  style={{
                    margin: 0,
                    fontSize: 13,
                    lineHeight: 1.5,
                    color: "var(--ink-soft)",
                  }}
                >
                  {c}
                </p>
              ))}
            </div>
          </SimsSurface>
        ) : (
          <SimsSurface
            className="card card-pad"
            style={{
              textAlign: "center",
              padding: "28px",
              marginBottom: 8,
              background: "var(--surface-2)",
            }}
          >
            <Icon
              name="clock"
              style={{
                width: 26,
                height: 26,
                color: "var(--ink-faint)",
                marginBottom: 8,
              }}
            />
            <div style={{ fontWeight: 700, fontSize: 13.5 }}>
              {p.from_waitlist ? "No caller comments yet" : "No feedback yet"}
            </div>
            <p className="faint" style={{ fontSize: 12.5, margin: "4px 0 0" }}>
              {p.from_waitlist
                ? "This person came from the waitlist; no contact notes have been logged."
                : "This sevadar is new or the team lead has not submitted the area feedback form."}
            </p>
          </SimsSurface>
        )}
      </div>

      {/* footer */}
      <div
        className="row"
        style={{
          gap: 10,
          padding: "14px 26px",
          borderTop: "1px solid var(--line)",
          background: "var(--surface)",
          flexShrink: 0,
        }}
      >
        <SimsActionButton
          className="btn btn-ghost grow"
          style={{ flex: 1 }}
          onClick={onClose}
        >
          Close
        </SimsActionButton>
        <button
          className={"btn grow " + (finalised ? "btn-soft" : "btn-primary")}
          style={{ flex: 1 }}
          disabled={finalise.isPending}
          onClick={() => finalise.mutate(p.id)}
        >
          {finalised ? (
            <>
              <Icon name="check" /> Finalised — undo
            </>
          ) : (
            <>
              <Icon name="check" /> Finalise decision
            </>
          )}
        </button>
      </div>
    </div>
  );
}
