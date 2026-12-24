import type { SessionLevel } from './daily-picks';
import { isSell, type Call } from './tonight';

// How a call is doing while the market is open, worked out from the day's open,
// high, low and last price in the same way as the tested plan.

/** NSE prices move in steps that grow with the price. */
export function tick(price: number) {
  const step = price < 1000 ? 0.05 : price < 5000 ? 0.1 : price < 10000 ? 0.5 : price < 20000 ? 1 : 5;
  return Math.round(price / step) * step;
}

export type Live =
  /** Opened too far down: the plan says to leave it alone. */
  | { kind: 'skipped'; open: number; gap: number }
  | { kind: 'open' | 'stopped' | 'target'; open: number; gap: number; stop: number; target: number | null; last: number | null; result: number | null };

/** Null until there is an opening price. Results are fractions, before costs. */
export function liveState(level: SessionLevel | undefined, call: Call): Live | null {
  if (!level?.open) return null;
  const sell = isSell(call);
  const { open, high, low, last } = level;
  const gap = open / call.close - 1;
  if (sell && call.skipGap !== null && gap < -call.skipGap) return { kind: 'skipped', open, gap };
  const stop = tick(sell ? open * (1 + call.stopPct) : open * (1 - call.stopPct));
  const target = sell && call.targetPct ? tick(open * (1 - call.targetPct)) : null;
  // When both were touched, the stop counts, as it did in testing.
  const stopped = sell ? high !== null && high >= stop : low !== null && low <= stop;
  const reached = target !== null && low !== null && low <= target;
  const result = stopped ? -call.stopPct : reached ? (call.targetPct as number) : last ? (sell ? 1 - last / open : last / open - 1) : null;
  return { kind: stopped ? 'stopped' : reached ? 'target' : 'open', open, gap, stop, target, last, result };
}
