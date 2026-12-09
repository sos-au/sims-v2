"use client";

/**
 * Summary bar — faithful port of the prototype's SummaryBar. Counts per action
 * (coloured dots), Current→New headcount with net delta, new-team M/F split,
 * and finalised progress. Driven entirely by the live proposals array so it
 * updates live as cards move between columns.
 */
import { Surface as SimsSurface } from "@/components/ui/material-controls";
import { Icon } from "@/components/icon";
import { ACTION_META, ACTION_ORDER } from "@/components/primitives";
import type { RotationProposal } from "@/lib/api-types";

export interface RotationStats {
  curTeam: number;
  newTeam: number;
  newM: number;
  newF: number;
  byAction: Record<string, number>;
}

/**
 * Team headcount (curTeam/newTeam/gender split) can be scoped to a single
 * filtered area — same current->new counts SplitView already shows per area
 * row — so coordinators allocating one area see that area's numbers instead
 * of the whole rotation's. byAction stays whole-rotation (Keep/Rotate/New/
 * Discontinue don't have an unambiguous single-area reading — a rotate can
 * cross areas on either side).
 */
export function computeStats(
  proposals: RotationProposal[],
  area?: string,
): RotationStats {
  const byAction: Record<string, number> = {};
  ACTION_ORDER.forEach(
    (a) => (byAction[a] = proposals.filter((p) => p.action === a).length),
  );

  const g = (arr: RotationProposal[], gen: string) =>
    arr.filter((p) => p.gender === gen).length;

  if (area && area !== "All areas") {
    const matches = (
      ref:
        { area?: string | null; sub_area?: string | null } | null | undefined,
    ) => ref?.area === area || ref?.sub_area === area;
    const cur = proposals.filter((p) => matches(p.current_area));
    const next = proposals.filter(
      (p) => p.action !== "DISCONTINUE" && matches(p.proposed_area),
    );
    return {
      curTeam: cur.length,
      newTeam: next.length,
      newM: g(next, "MALE"),
      newF: g(next, "FEMALE"),
      byAction,
    };
  }

  const cur = proposals.filter(
    (p) => p.action !== "NEW" && p.action !== "DISCONTINUE",
  );
  const next = proposals.filter((p) => p.action !== "DISCONTINUE");
  return {
    curTeam: cur.length,
    newTeam: next.length,
    newM: g(next, "MALE"),
    newF: g(next, "FEMALE"),
    byAction,
  };
}

export function SummaryBar({
  stats,
  finalised,
  total,
}: {
  stats: RotationStats;
  finalised: number;
  total: number;
}) {
  const M = ACTION_META;
  const net = stats.newTeam - stats.curTeam;
  return (
    <div
      className="row"
      style={{ gap: 14, alignItems: "stretch", flexWrap: "wrap" }}
    >
      {/* action counts */}
      <SimsSurface
        className="card card-pad"
        style={{
          flex: "2 1 380px",
          display: "flex",
          gap: 0,
          padding: "14px 6px",
        }}
      >
        {ACTION_ORDER.map((a) => (
          <div
            key={a}
            style={{
              flex: 1,
              textAlign: "center",
              borderRight:
                a !== "DISCONTINUE" ? "1px solid var(--line)" : "none",
            }}
          >
            <div className="row" style={{ justifyContent: "center", gap: 6 }}>
              <span
                className="badge-dot"
                style={{ background: M[a].color, width: 9, height: 9 }}
              />
              <span
                className="tnum"
                style={{ fontSize: 26, fontWeight: 800, color: "var(--ink)" }}
              >
                {stats.byAction[a]}
              </span>
            </div>
            <div className="faint" style={{ fontSize: 12, fontWeight: 600 }}>
              {M[a].label}
            </div>
          </div>
        ))}
      </SimsSurface>

      {/* team headcount */}
      <SimsSurface
        className="card card-pad"
        style={{ flex: "1 1 220px", padding: "14px 18px" }}
      >
        <div
          className="faint"
          style={{ fontSize: 12, fontWeight: 700, marginBottom: 8 }}
        >
          CURRENT → NEW TEAM
        </div>
        <div className="row" style={{ gap: 12, alignItems: "baseline" }}>
          <span
            className="tnum"
            style={{ fontSize: 24, fontWeight: 800, color: "var(--ink-mute)" }}
          >
            {stats.curTeam}
          </span>
          <Icon
            name="arrowRight"
            style={{ width: 18, height: 18, color: "var(--ink-faint)" }}
          />
          <span
            className="tnum"
            style={{ fontSize: 24, fontWeight: 800, color: "var(--indigo)" }}
          >
            {stats.newTeam}
          </span>
          <span
            className="faint"
            style={{ fontSize: 12.5, marginLeft: "auto" }}
          >
            {net >= 0 ? "+" : ""}
            {net} net
          </span>
        </div>
      </SimsSurface>

      {/* gender split */}
      <SimsSurface
        className="card card-pad"
        style={{ flex: "1 1 220px", padding: "14px 18px" }}
      >
        <div
          className="faint"
          style={{ fontSize: 12, fontWeight: 700, marginBottom: 8 }}
        >
          NEW TEAM · MALE / FEMALE
        </div>
        <GenderSplit m={stats.newM} f={stats.newF} />
      </SimsSurface>

      {/* progress */}
      <SimsSurface
        className="card card-pad"
        style={{ flex: "1 1 200px", padding: "14px 18px" }}
      >
        <div
          className="faint"
          style={{ fontSize: 12, fontWeight: 700, marginBottom: 8 }}
        >
          FINALISED
        </div>
        <div className="row" style={{ gap: 10, alignItems: "baseline" }}>
          <span
            className="tnum"
            style={{ fontSize: 24, fontWeight: 800, color: "var(--ink)" }}
          >
            {finalised}
            <span className="faint" style={{ fontSize: 15 }}>
              /{total}
            </span>
          </span>
          <div className="grow" style={{ flex: 1 }}>
            <div className="progress">
              <i
                style={{ width: (total ? (finalised / total) * 100 : 0) + "%" }}
              />
            </div>
          </div>
        </div>
      </SimsSurface>
    </div>
  );
}

function GenderSplit({ m, f }: { m: number; f: number }) {
  const total = m + f || 1;
  return (
    <div>
      <div
        style={{
          display: "flex",
          height: 12,
          borderRadius: 20,
          overflow: "hidden",
          border: "1px solid var(--line)",
        }}
      >
        <div
          style={{
            width: (m / total) * 100 + "%",
            background: "var(--indigo)",
          }}
        />
        <div
          style={{
            width: (f / total) * 100 + "%",
            background: "oklch(0.74 0.04 262)",
          }}
        />
      </div>
      <div
        className="row"
        style={{
          justifyContent: "space-between",
          marginTop: 6,
          fontSize: 12,
          fontWeight: 700,
        }}
      >
        <span style={{ color: "var(--indigo)" }}>{m} M</span>
        <span style={{ color: "var(--ink-mute)" }}>{f} F</span>
      </div>
    </div>
  );
}
