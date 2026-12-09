"use client";

/**
 * New rotation wizard — FULL PAGE (no drawers). Four steps:
 *   1. Setup    — pick a category (Property / Satsang / …) + year → create the cycle (DRAFT)
 *   2. Sevadars — add every active sevadar in the category as a KEEP proposal
 *   3. Waitlist — bring sangat people in as NEW proposals (top N by position, or hand-pick)
 *   4. Start    — open the cycle for review (IN_REVIEW) and land on the board
 */
import {
  ActionButton as SimsActionButton,
  Surface as SimsSurface,
} from "@/components/ui/material-controls";
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { feedback } from "@/lib/feedback";
import { Icon } from "@/components/icon";
import { fullName } from "@/components/primitives";
import { useCentre } from "@/components/centre-context";
import { getTodayIsoDate } from "@/lib/utils";
import {
  useRotationCategories,
  useCreateCycle,
  useGenerateProposals,
  useIntakeWaitlist,
  useStartCycle,
} from "@/lib/rotation-api";
import { useWaitlist } from "@/lib/people-api";

const inputStyle: React.CSSProperties = {
  border: "1px solid var(--line-strong)",
  borderRadius: 9,
  padding: "9px 12px",
  fontSize: 14,
  color: "var(--ink)",
  background: "var(--surface)",
  outline: "none",
  width: "100%",
};

const STEPS = ["Setup", "Sevadars", "Waitlist", "Start"];

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div
      className="row"
      style={{
        justifyContent: "space-between",
        padding: "9px 0",
        borderBottom: "1px solid var(--line-soft)",
      }}
    >
      <span className="faint" style={{ fontSize: 13 }}>
        {label}
      </span>
      <span style={{ fontSize: 13.5, fontWeight: 700, color: "var(--ink)" }}>
        {value}
      </span>
    </div>
  );
}

export default function NewRotationPage() {
  const router = useRouter();
  const { centre, centreId } = useCentre();
  const { data: categories = [] } = useRotationCategories(centreId);
  const createCycle = useCreateCycle();

  const [step, setStep] = React.useState(0);
  const [categoryId, setCategoryId] = React.useState("");
  const [year, setYear] = React.useState<number | null>(null);
  const defaultYear = Number(getTodayIsoDate().slice(0, 4));
  const selectedYear = year ?? defaultYear;
  const [cycle, setCycle] = React.useState<{ id: string; name: string } | null>(
    null,
  );
  const [sevadarCount, setSevadarCount] = React.useState<number | null>(null);
  const [intakeCount, setIntakeCount] = React.useState<number | null>(null);

  const [topN, setTopN] = React.useState(10);
  const [pickMode, setPickMode] = React.useState(false);
  const [picked, setPicked] = React.useState<Set<string>>(new Set());

  const cycleId = cycle?.id ?? "";
  const generate = useGenerateProposals(cycleId);
  const intake = useIntakeWaitlist();
  const start = useStartCycle(cycleId);
  const { data: waitlist } = useWaitlist({ centreId, offset: 0, limit: 200 });
  const waitItems = waitlist?.items ?? [];

  const categoryName = categories.find((c) => c.id === categoryId)?.name ?? "";

  const onCreate = () => {
    if (!centreId) return feedback.error("Select a centre first");
    if (!categoryId) return feedback.error("Pick a category");
    createCycle.mutate(
      {
        centre_id: centreId,
        category_area_id: categoryId,
        cycle_year: selectedYear,
      },
      {
        onSuccess: (c) => {
          setCycle({ id: c.id, name: c.name });
          setStep(1);
        },
        onError: (error: unknown) =>
          feedback.errorFrom(error, {
            title: "Could not create rotation",
            description: "Try again.",
          }),
      },
    );
  };

  const onGenerate = () => {
    generate.mutate(undefined, {
      onSuccess: (r) => {
        setSevadarCount(r.created);
        feedback.success(r.message);
      },
      onError: (error: unknown) =>
        feedback.errorFrom(error, {
          title: "Could not add sevadars",
          description: "Try again.",
        }),
    });
  };

  const onIntake = () => {
    const body = pickMode
      ? { waitlist_entry_ids: [...picked] }
      : { count: topN };
    intake.mutate(
      { cycleId, ...body },
      {
        onSuccess: (r) => {
          setIntakeCount(r.created);
          feedback.success(r.message);
          setStep(3);
        },
        onError: (error: unknown) =>
          feedback.errorFrom(error, {
            title: "Could not bring in waitlist people",
            description: "Try again.",
          }),
      },
    );
  };

  const onStart = () => {
    start.mutate(undefined, {
      onSuccess: (c) => {
        feedback.success("Rotation started");
        router.push(`/rotation/${c.id}`);
      },
      onError: (error: unknown) =>
        feedback.errorFrom(error, {
          title: "Could not start rotation",
          description: "Try again.",
        }),
    });
  };

  const togglePick = (id: string) =>
    setPicked((cur) => {
      const next = new Set(cur);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <div className="page fade-in field-sheet field-sheet-form">
      <div className="row" style={{ gap: 8, marginBottom: 16, fontSize: 13 }}>
        <Link className="btn btn-ghost btn-sm" href="/rotation">
          <Icon name="chevLeft" style={{ width: 15, height: 15 }} /> Rotation
        </Link>
      </div>

      <div className="page-head">
        <div>
          <div className="eyebrow">{centre?.name ?? "…"} · New rotation</div>
          <h1 className="title">Create a Rotation</h1>
          <p className="subtitle">
            Pick a category, add the sevadars, bring in waitlist sangat people,
            then start.
          </p>
        </div>
      </div>

      {/* stepper */}
      <div
        className="row"
        style={{ gap: 8, margin: "4px 0 20px", flexWrap: "wrap" }}
      >
        {STEPS.map((s, i) => (
          <div
            key={s}
            className="row"
            style={{
              gap: 8,
              padding: "7px 12px",
              borderRadius: 999,
              fontSize: 12.5,
              fontWeight: 700,
              background:
                i === step
                  ? "var(--indigo)"
                  : i < step
                    ? "var(--indigo-tint2)"
                    : "var(--paper-2)",
              color:
                i === step
                  ? "white"
                  : i < step
                    ? "var(--indigo-700)"
                    : "var(--ink-faint)",
              border:
                "1px solid " +
                (i <= step ? "var(--indigo-tint)" : "var(--line)"),
            }}
          >
            <span style={{ opacity: 0.85 }}>{i < step ? "✓" : i + 1}</span> {s}
          </div>
        ))}
      </div>

      {/* STEP 1 — setup */}
      {step === 0 && (
        <SimsSurface className="card card-pad" style={{ marginBottom: 16 }}>
          <h2 className="sec" style={{ fontSize: 14, marginBottom: 16 }}>
            Rotation setup
          </h2>
          <div
            style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}
          >
            <label className="col" style={{ gap: 6 }}>
              <span
                style={{
                  fontSize: 12.5,
                  fontWeight: 700,
                  color: "var(--ink-soft)",
                }}
              >
                Category
              </span>
              <select
                style={inputStyle}
                value={categoryId}
                onChange={(e) => setCategoryId(e.target.value)}
              >
                <option value="">Select a category…</option>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="col" style={{ gap: 6 }}>
              <span
                style={{
                  fontSize: 12.5,
                  fontWeight: 700,
                  color: "var(--ink-soft)",
                }}
              >
                Year
              </span>
              <input
                type="number"
                style={inputStyle}
                value={selectedYear}
                onChange={(e) =>
                  setYear(Number(e.target.value) || selectedYear)
                }
              />
            </label>
          </div>
          <div
            className="row"
            style={{ justifyContent: "flex-end", marginTop: 18 }}
          >
            <SimsActionButton
              className="btn btn-primary"
              disabled={!categoryId || createCycle.isPending}
              onClick={onCreate}
            >
              {createCycle.isPending ? "Creating…" : "Create & continue"}{" "}
              <Icon name="chevRight" />
            </SimsActionButton>
          </div>
        </SimsSurface>
      )}

      {/* STEP 2 — sevadars */}
      {step === 1 && (
        <SimsSurface className="card card-pad" style={{ marginBottom: 16 }}>
          <h2 className="sec" style={{ fontSize: 14, marginBottom: 6 }}>
            Add sevadars
          </h2>
          <p className="faint" style={{ fontSize: 12.5, marginBottom: 16 }}>
            Adds every active sevadar in <b>{categoryName}</b> as a KEEP
            proposal. You can rotate or discontinue them on the board
            afterwards.
          </p>
          {sevadarCount === null ? (
            <SimsActionButton
              className="btn btn-primary"
              disabled={generate.isPending}
              onClick={onGenerate}
            >
              <Icon name="people" />{" "}
              {generate.isPending
                ? "Adding…"
                : `Add all ${categoryName || "category"} sevadars`}
            </SimsActionButton>
          ) : (
            <span className="chip on" style={{ display: "inline-flex" }}>
              <Icon name="check" /> {sevadarCount} sevadars added
            </span>
          )}
          <div
            className="row"
            style={{ justifyContent: "space-between", marginTop: 20 }}
          >
            <SimsActionButton
              className="btn btn-ghost"
              onClick={() => setStep(0)}
            >
              Back
            </SimsActionButton>
            <SimsActionButton
              className="btn btn-primary"
              disabled={sevadarCount === null}
              onClick={() => setStep(2)}
            >
              Continue <Icon name="chevRight" />
            </SimsActionButton>
          </div>
        </SimsSurface>
      )}

      {/* STEP 3 — waitlist */}
      {step === 2 && (
        <SimsSurface className="card card-pad" style={{ marginBottom: 16 }}>
          <h2 className="sec" style={{ fontSize: 14, marginBottom: 6 }}>
            Bring in waitlist sangat people
          </h2>
          <p className="faint" style={{ fontSize: 12.5, marginBottom: 16 }}>
            Add waiting sangat people as NEW proposals — the top N by queue
            position, or hand-pick.
          </p>
          <div className="row" style={{ gap: 8, marginBottom: 16 }}>
            <button
              className={"chip" + (!pickMode ? " on" : "")}
              onClick={() => setPickMode(false)}
            >
              Top N by position
            </button>
            <button
              className={"chip" + (pickMode ? " on" : "")}
              onClick={() => setPickMode(true)}
            >
              Hand-pick
            </button>
          </div>

          {!pickMode ? (
            <label className="col" style={{ gap: 6, maxWidth: 220 }}>
              <span
                style={{
                  fontSize: 12.5,
                  fontWeight: 700,
                  color: "var(--ink-soft)",
                }}
              >
                How many?
              </span>
              <input
                type="number"
                min={0}
                style={inputStyle}
                value={topN}
                onChange={(e) =>
                  setTopN(Math.max(0, Number(e.target.value) || 0))
                }
              />
            </label>
          ) : (
            <SimsSurface
              className="card"
              style={{ maxHeight: 320, overflow: "auto" }}
            >
              {waitItems.length === 0 ? (
                <p
                  className="faint"
                  style={{ fontSize: 13, padding: 14, margin: 0 }}
                >
                  No one on the waitlist for this centre.
                </p>
              ) : (
                waitItems.map((w, i) => (
                  <label
                    key={w.id}
                    className="row"
                    style={{
                      gap: 10,
                      padding: "9px 14px",
                      borderTop:
                        i === 0 ? "none" : "1px solid var(--line-soft)",
                      cursor: "pointer",
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={picked.has(w.id)}
                      onChange={() => togglePick(w.id)}
                      style={{ accentColor: "var(--indigo-600)" }}
                    />
                    <span className="tnum faint" style={{ width: 26 }}>
                      {w.position ?? "—"}
                    </span>
                    <span
                      style={{
                        fontSize: 13.5,
                        fontWeight: 600,
                        color: "var(--ink)",
                      }}
                    >
                      {fullName(w.first_name, w.last_name)}
                    </span>
                  </label>
                ))
              )}
            </SimsSurface>
          )}

          <div
            className="row"
            style={{ justifyContent: "space-between", marginTop: 20 }}
          >
            <SimsActionButton
              className="btn btn-ghost"
              onClick={() => setStep(1)}
            >
              Back
            </SimsActionButton>
            <div className="row" style={{ gap: 10 }}>
              <SimsActionButton
                className="btn btn-ghost"
                onClick={() => {
                  setIntakeCount(0);
                  setStep(3);
                }}
              >
                Skip
              </SimsActionButton>
              <SimsActionButton
                className="btn btn-primary"
                disabled={intake.isPending || (pickMode && picked.size === 0)}
                onClick={onIntake}
              >
                {intake.isPending
                  ? "Adding…"
                  : pickMode
                    ? `Bring in ${picked.size}`
                    : `Bring in top ${topN}`}{" "}
                <Icon name="chevRight" />
              </SimsActionButton>
            </div>
          </div>
        </SimsSurface>
      )}

      {/* STEP 4 — review & start */}
      {step === 3 && (
        <SimsSurface className="card card-pad" style={{ marginBottom: 16 }}>
          <h2 className="sec" style={{ fontSize: 14, marginBottom: 6 }}>
            Review &amp; start
          </h2>
          <p className="faint" style={{ fontSize: 12.5, marginBottom: 16 }}>
            Starting opens the rotation for review — the board becomes the
            active working view.
          </p>
          <div className="col" style={{ gap: 0, marginBottom: 20 }}>
            <Row label="Rotation" value={cycle?.name ?? "—"} />
            <Row label="Category" value={categoryName} />
            <Row label="Year" value={String(year)} />
            <Row label="Sevadars (KEEP)" value={String(sevadarCount ?? 0)} />
            <Row label="Waitlist (NEW)" value={String(intakeCount ?? 0)} />
          </div>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <SimsActionButton
              className="btn btn-ghost"
              onClick={() => setStep(2)}
            >
              Back
            </SimsActionButton>
            <SimsActionButton
              className="btn btn-primary"
              disabled={start.isPending}
              onClick={onStart}
            >
              <Icon name="check" />{" "}
              {start.isPending ? "Starting…" : "Start rotation"}
            </SimsActionButton>
          </div>
        </SimsSurface>
      )}
    </div>
  );
}
