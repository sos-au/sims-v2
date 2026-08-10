/** Cache durations by data behaviour, not by screen. */
export const CACHE_POLICY = {
  operational: 0,
  reference: 5 * 60 * 1000,
  longReference: 60 * 60 * 1000,
  staticReference: Infinity,
} as const;
