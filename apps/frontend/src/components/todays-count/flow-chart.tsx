"use client";

/**
 * Check-ins per slot as columns and people on site as one line, on one people
 * axis. Drawn at the measured pixel width so the text keeps its size on a
 * phone. The table under it is the accessible view; the tooltip is a shortcut.
 */
import * as React from "react";
import type { TodaysCountSlot } from "@/lib/todays-count-api";
import { labelEvery, niceScale } from "./chart-scale";
import { centreClock, slotLabel } from "./todays-count-format";

const HEIGHT = 260;
const PAD = { top: 14, right: 30, bottom: 32, left: 46 };
const BAR_GAP = 2;
const BAR_RADIUS = 4;
const LABEL_GAP = 78;
const DEFAULT_WIDTH = 720;
const TIP_WIDTH = 210;

function useWidth(ref: React.RefObject<HTMLDivElement | null>) {
  const [width, setWidth] = React.useState(DEFAULT_WIDTH);
  React.useEffect(() => {
    const node = ref.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      setWidth(Math.round(entry.contentRect.width));
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [ref]);
  return width;
}

/** A column with rounded top corners, square on the baseline. */
function columnPath(x: number, top: number, width: number, base: number) {
  const r = Math.min(BAR_RADIUS, width / 2, base - top);
  return [
    `M${x},${base}`,
    `V${top + r}`,
    `Q${x},${top} ${x + r},${top}`,
    `H${x + width - r}`,
    `Q${x + width},${top} ${x + width},${top + r}`,
    `V${base}`,
    "Z",
  ].join(" ");
}

export function FlowChart({ slots }: { slots: TodaysCountSlot[] }) {
  const frameRef = React.useRef<HTMLDivElement>(null);
  const width = useWidth(frameRef);
  // useId output can hold characters that break a url(#id) reference.
  const hatchId = `todays-count-hatch${React.useId().replace(/[^\w-]/g, "")}`;
  const [active, setActive] = React.useState<number | null>(null);

  const highest = Math.max(
    ...slots.map((s) => Math.max(s.check_ins, s.currently_on_site)),
  );
  const { max, ticks } = niceScale(highest);
  const plotW = Math.max(width - PAD.left - PAD.right, 1);
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const base = PAD.top + plotH;
  const band = plotW / slots.length;
  const barW = Math.max(band - BAR_GAP, 1);
  const every = labelEvery(slots.length, plotW, LABEL_GAP);
  const y = (value: number) => base - (value / max) * plotH;
  const centre = (i: number) => PAD.left + i * band + band / 2;
  const line = slots
    .map((s, i) => `${centre(i)},${y(s.currently_on_site)}`)
    .join(" ");
  const lastIndex = slots.length - 1;
  const shown = active === null ? null : slots[active];

  return (
    <figure className="todays-count-chart">
      <ul className="todays-count-legend">
        <li>
          <span className="todays-count-key" data-series="check-ins" />
          Check-ins
        </li>
        <li>
          <span className="todays-count-key" data-series="on-site" />
          Currently on site
        </li>
      </ul>
      <div
        className="todays-count-chart-frame"
        ref={frameRef}
        onPointerLeave={() => setActive(null)}
      >
        <svg
          width={width}
          height={HEIGHT}
          role="img"
          aria-label="Check-ins in each slot as columns, and people currently on site as a line. The table below has the same figures."
        >
          <defs>
            <pattern
              id={hatchId}
              width="6"
              height="6"
              patternUnits="userSpaceOnUse"
              patternTransform="rotate(45)"
            >
              <rect
                width="6"
                height="6"
                className="todays-count-hatch-ground"
              />
              <line
                x1="0"
                y1="0"
                x2="0"
                y2="6"
                className="todays-count-hatch"
              />
            </pattern>
          </defs>
          {ticks.map((tick) => (
            <g key={tick}>
              <line
                className={
                  tick === 0
                    ? "todays-count-grid todays-count-baseline"
                    : "todays-count-grid"
                }
                x1={PAD.left}
                x2={PAD.left + plotW}
                y1={y(tick)}
                y2={y(tick)}
              />
              <text
                className="todays-count-axis"
                x={PAD.left - 10}
                y={y(tick)}
                textAnchor="end"
                dominantBaseline="middle"
              >
                {tick.toLocaleString("en-AU")}
              </text>
            </g>
          ))}
          {slots.map((s, i) =>
            s.check_ins > 0 ? (
              <path
                key={s.slot_start}
                className="todays-count-bar"
                data-current={s.in_progress ? "true" : undefined}
                style={s.in_progress ? { fill: `url(#${hatchId})` } : undefined}
                d={columnPath(
                  PAD.left + i * band + BAR_GAP / 2,
                  y(s.check_ins),
                  barW,
                  base,
                )}
              />
            ) : null,
          )}
          {active !== null ? (
            <line
              className="todays-count-crosshair"
              x1={centre(active)}
              x2={centre(active)}
              y1={PAD.top}
              y2={base}
            />
          ) : null}
          <polyline className="todays-count-line" points={line} />
          <circle
            className="todays-count-marker"
            cx={centre(lastIndex)}
            cy={y(slots[lastIndex].currently_on_site)}
            r={5}
          />
          {active !== null && active !== lastIndex ? (
            <circle
              className="todays-count-marker"
              cx={centre(active)}
              cy={y(slots[active].currently_on_site)}
              r={5}
            />
          ) : null}
          {slots.map((s, i) =>
            i % every === 0 ? (
              <text
                key={s.slot_start}
                className="todays-count-axis"
                x={centre(i)}
                y={base + 20}
                textAnchor="middle"
              >
                {centreClock(s.slot_start)}
              </text>
            ) : null,
          )}
          {slots.map((s, i) => (
            <rect
              key={s.slot_start}
              className="todays-count-hit"
              x={PAD.left + i * band}
              y={PAD.top}
              width={band}
              height={plotH}
              onPointerEnter={() => setActive(i)}
              onPointerDown={() => setActive(i)}
            />
          ))}
        </svg>
        {shown && active !== null ? (
          <div
            className="todays-count-tip"
            aria-hidden="true"
            style={{
              left: Math.min(
                Math.max(centre(active) - TIP_WIDTH / 2, 0),
                Math.max(width - TIP_WIDTH, 0),
              ),
            }}
          >
            <p className="todays-count-tip-slot">
              {slotLabel(shown)}
              {shown.in_progress ? <span> so far</span> : null}
            </p>
            <p>
              <span className="todays-count-key" data-series="check-ins" />
              Check-ins{" "}
              <strong>{shown.check_ins.toLocaleString("en-AU")}</strong>
            </p>
            <p>
              <span className="todays-count-key" data-series="on-site" />
              Currently on site{" "}
              <strong>{shown.currently_on_site.toLocaleString("en-AU")}</strong>
            </p>
          </div>
        ) : null}
      </div>
    </figure>
  );
}
