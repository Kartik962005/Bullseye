import type { LiveRecord, PlanStats } from './daily-picks';
import type { HueName } from './hues';
import { inr, weekday, whenIs } from './ui';

// Tonight's calls as the pages use them. The server makes this from the stored
// run (lib/server/tonight.ts); nothing here depends on how many calls there are.

export type NewsItem = { title: string; source: string; url: string | null; published: string | null };

export type Call = {
  symbol: string;
  ticker: string;
  name: string;
  sector: string;
  hue: HueName;
  side: 'SELL' | 'BUY';
  /** The close the plan is priced from. */
  close: number;
  /** Chance, in percent, that it trails the market (a sell) or beats it (a buy). */
  chance: number;
  /** Do not sell below this at the open. Null on calls without a tested opening rule. */
  sellAt: number | null;
  stop: number;
  target: number | null;
  stopPct: number;
  targetPct: number | null;
  /** How much of the trade is bought back at the target. */
  targetShare: number;
  skipGap: number | null;
  /** How far the share moves from its lowest to its highest price on a usual day, which the plan is sized to. */
  usualDay: number | null;
  /** How far below its open such a call typically closes. */
  usualClose: number | null;
  /** Round-trip costs, as a fraction of the trade. */
  cost: number;
  /** The model's likely range for the day, as prices. */
  low: number;
  high: number;
  dates: string[];
  closes: number[];
  /** What the share has been doing. Background for the reader, not the model's reasons. */
  facts: string[];
  news: NewsItem[];
  /** The first headline tells an event: a deal, a result, a ruling, a sharp move. */
  inTheNews: boolean;
};

export type Tonight = {
  /** The stored run, or null while the next list is not made yet. */
  id: string | null;
  /** When the server wrote this, and which day it was in India then. */
  at: string;
  today: string;
  target: string | null;
  dataDate: string | null;
  /** The tag of the model that made the list. */
  model: string | null;
  calls: Call[];
  /** Why the list is empty, when it is. */
  note: string | null;
  /** Percent of days on which a typical share trails the market. */
  typical: number | null;
  record: LiveRecord | null;
  tested: PlanStats | null;
  /** Company names of the shares in the record, by symbol. */
  names: Record<string, string>;
  /** The Nifty 50, drawn when there is no call to draw. */
  nifty: { dates: string[]; closes: number[] } | null;
};

/** One year of closes at most; the hero shows about six months. */
export const HERO_SESSIONS = 130;
/** The move talked about in "why": the last 20 sessions. */
export const LOOK_BACK = 20;

export const isSell = (call: Pick<Call, 'side'>) => call.side === 'SELL';

/** Half of the shares are bought back at the target and the rest by the close. */
export const inHalves = (call: Pick<Call, 'target' | 'targetShare'>) => call.target !== null && call.targetShare < 1;

/** The good end of the trade: the target, or the far end of the likely range. */
export const goalName = (call: Call) => (inHalves(call) ? 'Target (half)' : call.target ? 'Target' : isSell(call) ? 'Likely low' : 'Likely high');

/** Enough of a list to tell a share's reader that the share is not on it. */
export type PassedOver = { target: string; today: string; calls: number; sells: boolean };
export const passedOver = (list: Tonight): PassedOver | undefined =>
  list.target && list.calls.length ? { target: list.target, today: list.today, calls: list.calls.length, sells: list.calls.every(isSell) } : undefined;

/** "tomorrow", "today", "on Monday": the session the calls are for. */
export const sessionWord = (target: string, today: string) => whenIs(target, today);

/** "is likely to trail" for a sell, "is likely to beat" for a buy. */
export const verb = (call: Pick<Call, 'side'>) => (isSell(call) ? 'trail' : 'beat');

/** The share's own recent story: one line to say large, one to follow it. */
export function story(call: Call, today: string, target: string) {
  const last = call.closes.length - 1;
  const then = call.closes[Math.max(0, last - LOOK_BACK)];
  const move = (call.close / then - 1) * 100;
  const gap = call.facts.map(fact => fact.match(/(ahead of|behind) the Nifty by ([\d.]+) points/)).find(Boolean);
  const other = call.facts.find(fact => !/the Nifty by/.test(fact));
  const lines: string[] = [];
  if (gap) lines.push(`That is ${gap[2]} points ${gap[1]} the Nifty`);
  if (other) lines.push(`${lines.length ? 'and it' : 'It'} ${factPhrase(other)}`);
  return {
    head: [`It is ${move >= 0 ? 'up' : 'down'} ${Math.abs(move).toFixed(1)}%`, `over ${LOOK_BACK} sessions`] as const,
    move,
    rest: lines.length ? `${lines.join(', ')}.` : '',
    model: `Our model gives it a ${Math.round(call.chance)}% chance of ${isSell(call) ? 'trailing' : 'beating'} the market ${sessionWord(target, today)}.`,
  };
}

/** A context line from the server as the end of a sentence that starts with "it". */
export function factPhrase(fact: string) {
  const rsi = fact.match(/^RSI (\d+): (.*)$/);
  if (rsi) return /sold/.test(rsi[2]) ? `has been sold heavily (RSI ${rsi[1]})` : `has run up fast (RSI ${rsi[1]})`;
  const volume = fact.match(/^Volume ([\d.]+)x its 20-day average$/);
  if (volume) return `traded ${volume[1]} times its usual volume`;
  if (/^Trading near/.test(fact)) return `is ${fact[0].toLowerCase()}${fact.slice(1)}`;
  return `stands ${fact[0].toLowerCase()}${fact.slice(1)}`;
}

/** The same line on its own, as a sentence. */
export const factSentence = (fact: string) => {
  const gap = fact.match(/^(Up|Down) ([\d.]+)% over 20 sessions, (ahead of|behind) the Nifty by ([\d.]+) points$/);
  if (gap) return `It is ${gap[1].toLowerCase()} ${gap[2]}% over 20 sessions, ${gap[4]} points ${gap[3]} the Nifty.`;
  return `It ${factPhrase(fact)}.`;
};

/** Which day a close belongs to, in the sentence "sold at Thursday’s close". */
export const closeOf = (day: string | null) => (day ? `${weekday(day)}’s close` : 'the last close');

/** The orders for one call, in words. */
export function planText(call: Call) {
  if (!isSell(call)) {
    return `Buy at the 9:15 open. Set the stop at ${inr(call.stop)}, and sell whatever is left at 3:15. This side has no tested target yet.`;
  }
  const target = inHalves(call) ? 'the stop, and the target for half of the shares' : call.target ? 'the stop and the target' : 'the stop';
  return `Sell at ${call.sellAt ? `${inr(call.sellAt)} or better, placed between 9:00 and 9:08` : 'the 9:15 open'}. Once the order fills, set ${target}. Buy back whatever is left at 3:15.`;
}

// ── The size of a trade ─────────────────────────────────────────────────────

/** What a reader may choose as the most to lose on one call, in rupees. */
export const RISKS = [250, 500, 1000, 2000, 5000, 10000];
export const DEFAULT_RISK = 500;

/**
 * Shares are sized so that being stopped out, costs included, loses at most the
 * chosen amount. `at` is the result of closing the trade at a price.
 */
export function tradeOf(call: Pick<Call, 'side' | 'close' | 'stop' | 'cost'>, risk: number) {
  const { close, stop, cost } = call;
  const direction = isSell(call) ? 1 : -1;
  const perShare = Math.abs(stop - close) + close * cost;
  const shares = Math.floor(risk / perShare + 1e-9);
  const costs = shares * close * cost;
  return { shares, value: shares * close, perShare, at: (price: number) => shares * direction * (close - price) - costs };
}

// ── The record ──────────────────────────────────────────────────────────────

/** One bar of the record: what the trade made or lost on one call. */
export type Result = { date: string; symbol: string; side: 'SELL' | 'BUY'; move: number | null; made: number };

/** The graded calls of the last sessions, oldest first; skipped calls are left out. */
export function results(record: LiveRecord | null): Result[] {
  return (record?.sessions ?? [])
    .slice()
    .reverse()
    .flatMap(session =>
      session.calls
        .filter(call => call.plan !== 'skipped' && typeof call.plan_pct === 'number')
        .map(call => ({ date: session.date, symbol: call.symbol, side: call.direction, move: call.move_pct ?? null, made: call.plan_pct as number })),
    );
}

/** "145 of 272", for the last sessions, since the start, and on older data. */
export function tallies(record: LiveRecord | null, tested: PlanStats | null) {
  const rows: Array<{ name: string; wins: number; of: number }> = [];
  const recent = results(record);
  if (recent.length) rows.push({ name: `Last ${countWord(new Set(recent.map(r => r.date)).size)} sessions`, wins: recent.filter(r => r.made > 0).length, of: recent.length });
  if (record?.plan?.taken) rows.push({ name: `Since ${sinceText(record.since)}`, wins: record.plan.wins, of: record.plan.taken });
  if (tested) rows.push({ name: 'Older test data', wins: Math.round(tested.win_rate * tested.calls), of: tested.calls });
  return rows;
}

const COUNT = ['no', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten'];
export const countWord = (n: number) => COUNT[n] ?? String(n);

const MONTH = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
export const sinceText = (iso?: string | null) => {
  if (!iso) return 'the start';
  const [, m, d] = iso.slice(0, 10).split('-').map(Number);
  return `${d} ${MONTH[m - 1]}`;
};

/** "Tomorrow’s three", "Monday’s call": the list, by the session it is for. */
export function listName(target: string, today: string, calls: number) {
  const when = whenIs(target, today).replace(/^on /, '');
  return `${when[0].toUpperCase()}${when.slice(1)}’s ${calls === 1 ? 'call' : calls && COUNT[calls] ? COUNT[calls] : 'calls'}`;
}
