// The indicators under a share's chart: the usual textbook formulas over a year
// of daily bars, each with one sentence saying how to read its latest value.

export type DayBar = { date: string; open: number | null; high: number | null; low: number | null; close: number | null; volume: number | null };
type Values = Array<number | null>;
export type StudyLine = { name: string; values: Values; quiet?: boolean; bars?: boolean };
export type Study = {
  lines: StudyLine[];
  /** Levels that matter for reading it, such as 30 and 70 for RSI. */
  levels: number[];
  /** Fixed ends of the scale, where the indicator has them. */
  range?: [number, number];
  show: (value: number) => string;
  says: string;
};

type Full = { open: number[]; high: number[]; low: number[]; close: number[]; volume: number[] };

const window = (values: number[], n: number, of: (part: number[]) => number): Values => values.map((_, i) => (i + 1 < n ? null : of(values.slice(i + 1 - n, i + 1))));
const sum = (values: number[]) => values.reduce((a, b) => a + b, 0);
const mean = (values: number[]) => sum(values) / values.length;

export const sma = (values: number[], n: number) => window(values, n, mean);
export function ema(values: number[], n: number): Values {
  let last = values[0];
  return values.map((v, i) => {
    last = i ? last + (2 / (n + 1)) * (v - last) : v;
    return i + 1 < n ? null : last;
  });
}
/** Wilder's running average, from the mean of the first n values. */
function wilder(values: number[], n: number, from = 0): Values {
  let last = 0;
  return values.map((v, i) => {
    const seen = i - from + 1;
    if (seen < n) return null;
    last = seen === n ? mean(values.slice(from, i + 1)) : (last * (n - 1) + v) / n;
    return last;
  });
}

export function rsi(close: number[], n = 14): Values {
  // Smoothed from the first day on, like the RSI in our nightly table.
  let [up, down] = [0, 0];
  return close.map((c, i) => {
    const move = i ? c - close[i - 1] : 0;
    up += (Math.max(move, 0) - up) / n;
    down += (Math.max(-move, 0) - down) / n;
    if (i + 1 < n) return null;
    return down === 0 ? 100 : 100 - 100 / (1 + up / down);
  });
}

const trueRange = ({ high, low, close }: Full) => high.map((h, i) => (i ? Math.max(h, close[i - 1]) - Math.min(low[i], close[i - 1]) : h - low[i]));
export const atr = (bars: Full, n = 14) => wilder(trueRange(bars), n);

export function adx(bars: Full, n = 14): Values {
  const { high, low } = bars;
  const rises = high.map((h, i) => (i ? h - high[i - 1] : 0));
  const falls = low.map((l, i) => (i ? low[i - 1] - l : 0));
  const range = wilder(trueRange(bars), n, 1);
  const plus = wilder(rises.map((r, i) => (r > falls[i] && r > 0 ? r : 0)), n, 1);
  const minus = wilder(falls.map((f, i) => (f > rises[i] && f > 0 ? f : 0)), n, 1);
  const spread = range.map((r, i) => {
    const [p, m] = [plus[i], minus[i]];
    return r === null || p === null || m === null ? 0 : p + m === 0 ? 0 : (100 * Math.abs(p - m)) / (p + m);
  });
  return wilder(spread, n, n);
}

export function macd(close: number[]): { line: Values; signal: Values } {
  const [fast, slow] = [ema(close, 12), ema(close, 26)];
  const line = close.map((_, i) => (slow[i] === null ? null : fast[i]! - slow[i]!));
  const known = line.filter((v): v is number => v !== null);
  return { line, signal: [...line.slice(0, line.length - known.length), ...ema(known, 9)] };
}

const highest = (values: number[], n: number) => window(values, n, part => Math.max(...part));
const lowest = (values: number[], n: number) => window(values, n, part => Math.min(...part));

/** Where the close stands between the lowest low and the highest high of n days, 0 to 100. */
export function stochastic({ high, low, close }: Full, n = 14): Values {
  const [top, bottom] = [highest(high, n), lowest(low, n)];
  return close.map((c, i) => (top[i] === null ? null : top[i] === bottom[i] ? 50 : (100 * (c - bottom[i]!)) / (top[i]! - bottom[i]!)));
}

export function cci({ high, low, close }: Full, n = 20): Values {
  const typical = close.map((c, i) => (high[i] + low[i] + c) / 3);
  return window(typical, n, part => {
    const middle = mean(part);
    const spread = mean(part.map(v => Math.abs(v - middle)));
    return spread === 0 ? 0 : (part[n - 1] - middle) / (0.015 * spread);
  });
}

export function moneyFlow({ high, low, close, volume }: Full, n = 14): Values {
  const typical = close.map((c, i) => (high[i] + low[i] + c) / 3);
  const flow = typical.map((t, i) => (i ? Math.sign(t - typical[i - 1]) * t * volume[i] : 0));
  return flow.map((_, i) => {
    if (i < n) return null;
    const part = flow.slice(i + 1 - n, i + 1);
    const [into, out] = [sum(part.filter(v => v > 0)), -sum(part.filter(v => v < 0))];
    return into + out === 0 ? 50 : (100 * into) / (into + out);
  });
}

export function bollinger(close: number[], n = 20): { top: Values; middle: Values; bottom: Values } {
  const middle = sma(close, n);
  const spread = window(close, n, part => Math.sqrt(mean(part.map(v => (v - mean(part)) ** 2))));
  return { top: middle.map((m, i) => (m === null ? null : m + 2 * spread[i]!)), middle, bottom: middle.map((m, i) => (m === null ? null : m - 2 * spread[i]!)) };
}

export function onBalance({ close, volume }: Full): number[] {
  let total = 0;
  return close.map((c, i) => (total += i ? Math.sign(c - close[i - 1]) * volume[i] : 0));
}

// ── What the page offers ────────────────────────────────────────────────────

const end = (values: Values) => values[values.length - 1] ?? null;
const one = (v: number) => v.toFixed(1);
const price = (v: number) => v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const amount = (v: number) => {
  const size = Math.abs(v);
  const text = size >= 1e7 ? `${(size / 1e7).toFixed(2)} crore` : size >= 1e5 ? `${(size / 1e5).toFixed(2)} lakh` : Math.round(size).toLocaleString('en-IN');
  return v < 0 ? `−${text}` : text;
};
const gauge = (v: number, low: number, high: number) => (v < low ? 'That is low: it has been sold hard.' : v > high ? 'That is high: it has run up fast.' : 'That is in the middle, neither stretched nor sold out.');
const against = (now: number, line: number | null, name: string) => {
  if (line === null) return null;
  const gap = one(Math.abs(now / line - 1) * 100);
  return gap === '0.0' ? `level with ${name}` : `${gap}% ${now >= line ? 'above' : 'below'} ${name}`;
};

type Maker = { id: string; name: string; make: (bars: Full) => Study };

const MAKERS: Maker[] = [
  {
    id: 'averages',
    name: 'Moving averages',
    make: bars => {
      const [d20, d50, d200] = [20, 50, 200].map(n => sma(bars.close, n));
      const now = bars.close[bars.close.length - 1];
      const parts = [against(now, end(d20), 'its 20-day average'), against(now, end(d50), 'its 50-day average'), against(now, end(d200), 'its 200-day average')].filter(Boolean);
      return {
        lines: [
          { name: 'Close', values: bars.close },
          { name: '20 days', values: d20, quiet: true },
          { name: '50 days', values: d50, quiet: true },
          { name: '200 days', values: d200, quiet: true },
        ],
        levels: [],
        show: price,
        says: parts.length ? `The price is ${parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0]}.` : 'There are too few days to average.',
      };
    },
  },
  {
    id: 'rsi',
    name: 'RSI, 14 days',
    make: bars => {
      const values = rsi(bars.close);
      const now = end(values);
      return { lines: [{ name: 'RSI', values }], levels: [30, 70], range: [0, 100], show: one, says: now === null ? 'There are too few days for it.' : `RSI is ${one(now)}. ${gauge(now, 30, 70)}` };
    },
  },
  {
    id: 'macd',
    name: 'MACD, 12 and 26 days',
    make: bars => {
      const { line, signal } = macd(bars.close);
      const [now, of] = [end(line), end(signal)];
      return {
        lines: [
          { name: 'MACD', values: line },
          { name: 'Signal', values: signal, quiet: true },
        ],
        levels: [0],
        show: v => v.toFixed(2),
        says: now === null || of === null ? 'There are too few days for it.' : `MACD is ${now >= of ? 'above' : 'below'} its signal line, so the last weeks are ${now >= of ? 'stronger' : 'weaker'} than the ones before.`,
      };
    },
  },
  {
    id: 'bollinger',
    name: 'Bollinger bands, 20 days',
    make: bars => {
      const { top, bottom } = bollinger(bars.close);
      const [now, a, b] = [bars.close[bars.close.length - 1], end(top), end(bottom)];
      const place = a === null || b === null || a === b ? null : ((now - b) / (a - b)) * 100;
      return {
        lines: [
          { name: 'Close', values: bars.close },
          { name: 'Upper band', values: top, quiet: true },
          { name: 'Lower band', values: bottom, quiet: true },
        ],
        levels: [],
        show: price,
        says: place === null ? 'There are too few days for it.' : place > 100 ? 'The price is above its upper band, which is rare and rarely lasts.' : place < 0 ? 'The price is below its lower band, which is rare and rarely lasts.' : `The price stands ${Math.round(place)}% of the way up from its lower band to its upper one.`,
      };
    },
  },
  {
    id: 'stochastic',
    name: 'Stochastic, 14 days',
    make: bars => {
      const fast = stochastic(bars);
      const known = fast.filter((v): v is number => v !== null);
      const now = end(fast);
      return {
        lines: [
          { name: 'Stochastic', values: fast },
          { name: '3-day average', values: [...fast.slice(0, fast.length - known.length), ...sma(known, 3)], quiet: true },
        ],
        levels: [20, 80],
        range: [0, 100],
        show: one,
        says: now === null ? 'There are too few days for it.' : `The close stands ${Math.round(now)}% of the way up its range of the last 14 days. ${gauge(now, 20, 80)}`,
      };
    },
  },
  {
    id: 'atr',
    name: 'Average true range, 14 days',
    make: bars => {
      const values = atr(bars).map((v, i) => (v === null ? null : (v / bars.close[i]) * 100));
      const now = end(values);
      return { lines: [{ name: 'Range', values }], levels: [], show: v => `${v.toFixed(2)}%`, says: now === null ? 'There are too few days for it.' : `It moves about ${one(now)}% from its low to its high on a usual day.` };
    },
  },
  {
    id: 'adx',
    name: 'ADX, 14 days',
    make: bars => {
      const values = adx(bars);
      const now = end(values);
      return {
        lines: [{ name: 'ADX', values }],
        levels: [25],
        show: one,
        says: now === null ? 'There are too few days for it.' : `ADX is ${one(now)}. ${now >= 25 ? 'Above 25 the share is in a clear trend, up or down.' : 'Below 25 the share has no clear trend.'}`,
      };
    },
  },
  {
    id: 'volume',
    name: 'Volume',
    make: bars => {
      const usual = sma(bars.volume, 20);
      const [now, middle] = [bars.volume[bars.volume.length - 1], end(usual)];
      return {
        lines: [
          { name: 'Volume', values: bars.volume, bars: true },
          { name: '20-day average', values: usual, quiet: true },
        ],
        levels: [],
        show: amount,
        says: !middle ? `${amount(now)} shares changed hands on the last day.` : `${amount(now)} shares changed hands on the last day, ${one(now / middle)} times the usual.`,
      };
    },
  },
  {
    id: 'obv',
    name: 'On-balance volume',
    make: bars => {
      const values = onBalance(bars);
      const change = values.length > 20 ? values[values.length - 1] - values[values.length - 21] : 0;
      return { lines: [{ name: 'On-balance volume', values }], levels: [], show: amount, says: `Over the last month more shares traded on ${change >= 0 ? 'rising' : 'falling'} days than on ${change >= 0 ? 'falling' : 'rising'} ones.` };
    },
  },
  {
    id: 'mfi',
    name: 'Money flow index, 14 days',
    make: bars => {
      const values = moneyFlow(bars);
      const now = end(values);
      return { lines: [{ name: 'Money flow', values }], levels: [20, 80], range: [0, 100], show: one, says: now === null ? 'There are too few days for it.' : `Money flow is ${one(now)}. It is RSI with volume counted in. ${gauge(now, 20, 80)}` };
    },
  },
  {
    id: 'cci',
    name: 'CCI, 20 days',
    make: bars => {
      const values = cci(bars);
      const now = end(values);
      return { lines: [{ name: 'CCI', values }], levels: [-100, 100], show: v => v.toFixed(0), says: now === null ? 'There are too few days for it.' : `CCI is ${now.toFixed(0)}. ${gauge(now, -100, 100)}` };
    },
  },
  {
    id: 'williams',
    name: 'Williams %R, 14 days',
    make: bars => {
      const values = stochastic(bars).map(v => (v === null ? null : v - 100));
      const now = end(values);
      return { lines: [{ name: 'Williams %R', values }], levels: [-80, -20], range: [-100, 0], show: one, says: now === null ? 'There are too few days for it.' : `Williams %R is ${one(now)}. ${gauge(now, -80, -20)}` };
    },
  },
  {
    id: 'donchian',
    name: 'High and low of 20 days',
    make: bars => {
      const [top, bottom] = [highest(bars.high, 20), lowest(bars.low, 20)];
      const [now, a, b] = [bars.close[bars.close.length - 1], end(top), end(bottom)];
      return {
        lines: [
          { name: 'Close', values: bars.close },
          { name: 'Highest', values: top, quiet: true },
          { name: 'Lowest', values: bottom, quiet: true },
        ],
        levels: [],
        show: price,
        says: a === null || b === null ? 'There are too few days for it.' : `In 20 days it has been as high as ${price(a)} and as low as ${price(b)}. It is ${one((1 - now / a) * 100)}% under the high.`,
      };
    },
  },
  {
    id: 'roc',
    name: 'Change over 10 days',
    make: bars => {
      const values = bars.close.map((c, i) => (i < 10 ? null : (c / bars.close[i - 10] - 1) * 100));
      const now = end(values);
      return { lines: [{ name: 'Change', values }], levels: [0], show: v => `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(1)}%`, says: now === null ? 'There are too few days for it.' : `It is ${one(Math.abs(now))}% ${now >= 0 ? 'higher' : 'lower'} than ten sessions ago.` };
    },
  },
];

export const STUDIES = MAKERS.map(({ id, name }) => ({ id, name }));

/** Works out one indicator, or null when the share has too little history. */
export function studyOf(id: string, bars: DayBar[]): (Study & { dates: string[] }) | null {
  const kept = bars.filter(b => b.close && b.high && b.low && b.open);
  if (kept.length < 30) return null;
  const full: Full = {
    open: kept.map(b => b.open!),
    high: kept.map(b => b.high!),
    low: kept.map(b => b.low!),
    close: kept.map(b => b.close!),
    volume: kept.map(b => b.volume ?? 0),
  };
  const maker = MAKERS.find(m => m.id === id) ?? MAKERS[0];
  return { ...maker.make(full), dates: kept.map(b => b.date) };
}
