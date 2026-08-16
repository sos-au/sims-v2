"use client";

/**
 * Dashboard — coordinator landing. Faithful port of screen-dashboard.jsx.
 * The rotation-in-progress card is wired to the live cycle + proposals API;
 * WWCC/induction attention uses the live compliance summary when permitted.
 * Remaining live-event / allocation cards are static design fixtures.
 */
import Link from "next/link";
import { Icon } from "@/components/icon";
import {
  Badge,
  ProgressBar,
  Stat,
  ACTION_META,
  ACTION_ORDER,
} from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { useRotationCycles, useProposals } from "@/lib/rotation-api";
import { useSevadars, useWaitlist } from "@/lib/people-api";
import { useComplianceSummary } from "@/lib/compliance-api";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { formatDisplayDate } from "@/lib/utils";

export default function DashboardPage() {
  const { centre, centreId } = useCentre();
  const centreName = centre?.name ?? "…";
  const { can } = useCurrentUser();

  const { data: cycles } = useRotationCycles(centreId);
  const cycle = cycles?.[0];
  const { data: proposals } = useProposals(cycle?.id ?? null);
  const { data: waitlist } = useWaitlist({ centreId });
  const { data: activeSevadars } = useSevadars({
    centreId,
    status: "ACTIVE",
    limit: 1,
  });
  const { data: compliance } = useComplianceSummary(
    centreId,
    can("reports.certificate.read") || can("reports.induction.read"),
  );

  const total = proposals?.length ?? cycle?.total_proposals ?? 0;
  const finalised =
    proposals?.filter((p) => p.status === "CONFIRMED").length ??
    cycle?.confirmed_proposals ??
    0;
  const byAction = (a: string) =>
    proposals?.filter((p) => p.action === a).length ??
    cycle?.by_action?.[a as keyof typeof cycle.by_action] ??
    0;
  const waitlistCount = waitlist?.total ?? 0;
  const uncontacted =
    waitlist?.items.filter((w) => (w.notes ?? "").includes("0 contact"))
      .length ?? 0;
  const wwccAttention =
    (compliance?.certificate_expired ?? 0) +
    (compliance?.certificate_expiring ?? 0) +
    (compliance?.certificate_missing ?? 0);
  const inductionAttention = compliance?.induction_incomplete ?? 0;

  return (
    <div className="page fade-in">
      <div className="page-head">
        <div>
          <div className="eyebrow">{centreName} Centre · Today</div>
          <h1 className="title">Dashboard</h1>
          <p className="subtitle">
            Here is what is happening across {centreName} this week.
          </p>
        </div>
        <div className="row" style={{ gap: 10 }}>
          <Link className="btn btn-ghost" href="/attendance">
            <Icon name="qr" /> Check-in
          </Link>
        </div>
      </div>

      {/* stat row */}
      <div
        className="dash-stats"
        style={{ gap: 16, marginBottom: 24, alignItems: "stretch" }}
      >
        <Stat
          label="Active sevadars"
          value={activeSevadars ? activeSevadars.total.toLocaleString() : "—"}
          sub="this centre"
        />
        <Stat
          label="Rotation proposals"
          value={total}
          sub={`${finalised} finalised`}
        />
        <Stat label="This week's seva" value="3" sub="events scheduled" />
        <Stat
          label="Waitlist"
          value={waitlistCount}
          sub={`${uncontacted} awaiting contact`}
          accent="var(--warn)"
        />
      </div>

      <div
        className="dash-cols"
        style={{ display: "grid", gap: 20, alignItems: "start" }}
      >
        {/* left column */}
        <div className="col" style={{ gap: 20 }}>
          {/* live event (static fixture) */}
          <div className="card" style={{ overflow: "hidden" }}>
            <div
              className="card-pad"
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                borderBottom: "1px solid var(--line)",
              }}
            >
              <div className="row" style={{ gap: 11 }}>
                <span
                  style={{
                    width: 9,
                    height: 9,
                    borderRadius: "50%",
                    background: "var(--gold)",
                    boxShadow: "0 0 0 4px var(--gold-tint)",
                  }}
                />
                <h2 className="sec">Live now · Sunday Satsang</h2>
                <Badge kind="warn">In Progress</Badge>
              </div>
              <Link className="btn btn-soft btn-sm" href="/attendance">
                Open check-in <Icon name="arrowRight" />
              </Link>
            </div>
            <div
              className="card-pad"
              style={{ display: "flex", gap: 28, alignItems: "center" }}
            >
              <div
                style={{
                  position: "relative",
                  width: 118,
                  height: 118,
                  flexShrink: 0,
                }}
              >
                <Donut value={214} max={280} />
              </div>
              <div className="grow" style={{ flex: 1 }}>
                <div className="row" style={{ gap: 28, marginBottom: 14 }}>
                  <div>
                    <div className="stat-num" style={{ fontSize: 24 }}>
                      214
                    </div>
                    <div className="faint" style={{ fontSize: 12 }}>
                      Checked in
                    </div>
                  </div>
                  <div>
                    <div
                      className="stat-num"
                      style={{ fontSize: 24, color: "var(--ink-mute)" }}
                    >
                      66
                    </div>
                    <div className="faint" style={{ fontSize: 12 }}>
                      Awaiting
                    </div>
                  </div>
                  <div>
                    <div
                      className="stat-num"
                      style={{ fontSize: 24, color: "var(--ink-mute)" }}
                    >
                      280
                    </div>
                    <div className="faint" style={{ fontSize: 12 }}>
                      Expected
                    </div>
                  </div>
                </div>
                <div
                  className="faint"
                  style={{ fontSize: 12.5, marginBottom: 6 }}
                >
                  Last check-in 2 minutes ago · 10:00
                </div>
                <ProgressBar value={214} max={280} color="var(--gold)" />
              </div>
            </div>
          </div>

          {/* rotation status — WIRED LIVE */}
          {cycle && (
            <div
              className="card card-pad"
              style={{
                background:
                  "linear-gradient(120deg, var(--indigo-tint2), var(--surface))",
              }}
            >
              <div
                className="row"
                style={{ justifyContent: "space-between", marginBottom: 14 }}
              >
                <div className="row" style={{ gap: 10 }}>
                  <Icon name="rotation" style={{ color: "var(--indigo)" }} />
                  <h2 className="sec">Rotation in progress · Satsang</h2>
                </div>
                <Badge kind="indigo">
                  Closes {formatDisplayDate(cycle.target_close_at) ?? "not set"}
                </Badge>
              </div>
              <p
                className="muted"
                style={{ fontSize: 13.5, margin: "0 0 16px", lineHeight: 1.5 }}
              >
                {cycle.name} opened{" "}
                {formatDisplayDate(cycle.opens_at) ?? "not set"}. {finalised} of{" "}
                {total} proposals finalised.
              </p>
              <ProgressBar value={finalised} max={total || 1} />
              <div
                className="row"
                style={{ justifyContent: "space-between", marginTop: 16 }}
              >
                <div className="row" style={{ gap: 16, flexWrap: "wrap" }}>
                  {ACTION_ORDER.map((a) => (
                    <span
                      key={a}
                      className="row"
                      style={{
                        gap: 6,
                        fontSize: 12.5,
                        fontWeight: 600,
                        color: "var(--ink-soft)",
                      }}
                    >
                      <span
                        className="badge-dot"
                        style={{
                          background: ACTION_META[a].color,
                          width: 8,
                          height: 8,
                        }}
                      />
                      {byAction(a)} {ACTION_META[a].label}
                    </span>
                  ))}
                </div>
                <Link className="btn btn-primary btn-sm" href="/rotation">
                  Open planner <Icon name="arrowRight" />
                </Link>
              </div>
            </div>
          )}
        </div>

        {/* right column */}
        <div className="col" style={{ gap: 20 }}>
          <div className="card card-pad">
            <h2 className="sec" style={{ marginBottom: 12 }}>
              Needs attention
            </h2>
            <div className="col" style={{ gap: 10 }}>
              {can("reports.certificate.read") && (
                <Attn
                  icon="warning"
                  color="var(--danger)"
                  title={
                    wwccAttention === 0
                      ? "WWCC certificates up to date"
                      : `${wwccAttention} WWCC issue${wwccAttention === 1 ? "" : "s"}`
                  }
                  sub={
                    compliance
                      ? `${compliance.certificate_expired} expired · ${compliance.certificate_expiring} expiring · ${compliance.certificate_missing} missing`
                      : "Loading compliance summary…"
                  }
                  href="/reports/certificates"
                />
              )}
              {can("reports.induction.read") && (
                <Attn
                  icon="warning"
                  color="var(--danger)"
                  title={
                    inductionAttention === 0
                      ? "Induction up to date"
                      : `${inductionAttention} induction incomplete`
                  }
                  sub="Active sevadars who haven't completed induction"
                  href="/reports/induction"
                />
              )}
              <Attn
                icon="waitlist"
                color="var(--gold)"
                title={`${waitlistCount} on the waitlist`}
                sub="Review queue position and contact log"
                href="/waitlist"
              />
              <Attn
                icon="rotation"
                color="var(--indigo)"
                title={`${total - finalised} rotation proposals open`}
                sub="Awaiting lead feedback or decision"
                href="/rotation"
              />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function Attn({
  icon,
  color,
  title,
  sub,
  href,
}: {
  icon: string;
  color: string;
  title: string;
  sub: string;
  href: string;
}) {
  return (
    <Link
      href={href}
      className="row"
      style={{
        gap: 12,
        padding: "11px 12px",
        borderRadius: 10,
        border: "1px solid var(--line)",
        background: "var(--surface-2)",
        textAlign: "left",
        width: "100%",
      }}
    >
      <span
        style={{
          width: 34,
          height: 34,
          borderRadius: 9,
          display: "grid",
          placeItems: "center",
          background: "var(--surface)",
          color,
          border: "1px solid var(--line)",
          flexShrink: 0,
        }}
      >
        <Icon name={icon} style={{ width: 17, height: 17 }} />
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
          {title}
        </span>
        <span className="faint" style={{ fontSize: 12 }}>
          {sub}
        </span>
      </span>
      <Icon
        name="chevRight"
        style={{ width: 16, height: 16, color: "var(--ink-faint)" }}
      />
    </Link>
  );
}

function Donut({ value, max }: { value: number; max: number }) {
  const pct = value / max;
  const r = 50;
  const c = 2 * Math.PI * r;
  return (
    <svg
      viewBox="0 0 120 120"
      style={{ width: 118, height: 118, transform: "rotate(-90deg)" }}
    >
      <circle
        cx="60"
        cy="60"
        r={r}
        fill="none"
        stroke="var(--line)"
        strokeWidth="12"
      />
      <circle
        cx="60"
        cy="60"
        r={r}
        fill="none"
        stroke="var(--gold)"
        strokeWidth="12"
        strokeLinecap="round"
        strokeDasharray={`${c * pct} ${c}`}
      />
      <text
        x="60"
        y="56"
        textAnchor="middle"
        transform="rotate(90 60 60)"
        style={{ fontSize: 26, fontWeight: 800, fill: "var(--ink)" }}
      >
        {Math.round(pct * 100)}%
      </text>
      <text
        x="60"
        y="74"
        textAnchor="middle"
        transform="rotate(90 60 60)"
        style={{ fontSize: 11, fontWeight: 600, fill: "var(--ink-mute)" }}
      >
        arrived
      </text>
    </svg>
  );
}
