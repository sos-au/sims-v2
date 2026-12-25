const MAX_INTERVALS = 5;
const STEPS = [1, 2, 5];

/** A y scale for whole people: a top of 1, 2 or 5 times a power of ten. */
export function niceScale(value: number): { max: number; ticks: number[] } {
  if (!(value > 0)) return { max: 1, ticks: [0, 1] };
  const raw = value / MAX_INTERVALS;
  const power = 10 ** Math.floor(Math.log10(raw));
  const factor = STEPS.find((s) => s * power >= raw) ?? 10;
  const step = Math.max(1, factor * power);
  const max = Math.ceil(value / step) * step;
  const ticks = Array.from({ length: max / step + 1 }, (_, i) => i * step);
  return { max, ticks };
}

/** Label every nth slot so neighbouring time labels keep `minGap` pixels apart. */
export function labelEvery(
  slots: number,
  width: number,
  minGap: number,
): number {
  if (slots <= 0 || width <= 0) return 1;
  return Math.max(1, Math.ceil(minGap / (width / slots)));
}
