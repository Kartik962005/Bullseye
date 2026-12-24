import type { ScreenMetricRow } from '@/app/screens/screen-data';
import { hueForSector, type HueName } from './hues';
import { hueOf, sharePath, type Share } from './market';
import { shareName } from './share-names';
import { inr, pct } from './ui';

// The columns a table of shares can show, and the rows that fill them. Rows come
// from the market table in the browser or from the server's screener.

type Column = { name: string; print: (value: number) => string; signed?: boolean; get: (row: ScreenMetricRow) => number | null | undefined };

const one = (v: number) => v.toFixed(1);
const two = (v: number) => v.toFixed(2);
const share = (v: number) => `${v.toFixed(1)}%`;
const move = (v: number) => pct(v, 1);
const amount = (v: number) => (v >= 1e7 ? `${(v / 1e7).toFixed(1)} crore` : v >= 1e5 ? `${(v / 1e5).toFixed(1)} lakh` : inr(v, 0));
const tech = (row: ScreenMetricRow) => row.technical ?? {};

export const COLUMNS: Record<string, Column> = {
  price: { name: 'Price', get: r => r.cmp, print: v => inr(v) },
  change: { name: 'Day', get: r => tech(r).todayReturnPct, print: v => pct(v), signed: true },
  mcap: { name: 'Market value', get: r => r.marketCapCr, print: v => `₹${inr(v, 0)} cr` },
  pe: { name: 'P/E', get: r => r.pe, print: one },
  pb: { name: 'Price to book', get: r => r.priceToBook, print: two },
  roe: { name: 'ROE', get: r => r.roe, print: share },
  de: { name: 'Debt to equity', get: r => r.debtToEquity, print: two },
  dy: { name: 'Dividend', get: r => r.divYield, print: v => `${v.toFixed(2)}%` },
  revg: { name: 'Sales growth', get: r => r.revenueGrowth3Yr, print: move },
  profg: { name: 'Profit growth', get: r => r.profitGrowth3Yr, print: move },
  qeg: { name: 'Quarter’s profit', get: r => r.qtrProfitVar, print: move },
  opm: { name: 'Operating margin', get: r => r.operatingMargin, print: share },
  npm: { name: 'Net margin', get: r => r.profitMargin, print: share },
  beta: { name: 'Beta', get: r => r.beta, print: two },
  rsi: { name: 'RSI', get: r => tech(r).rsi14, print: v => v.toFixed(0) },
  mfi: { name: 'Money flow', get: r => tech(r).mfi14, print: v => v.toFixed(0) },
  ret1w: { name: 'One week', get: r => tech(r).return1wPct, print: move, signed: true },
  ret1m: { name: 'One month', get: r => tech(r).return1mPct, print: move, signed: true },
  ret3m: { name: 'Three months', get: r => tech(r).return3mPct, print: move, signed: true },
  ret6m: { name: 'Six months', get: r => tech(r).return6mPct, print: move, signed: true },
  ret1y: { name: 'One year', get: r => tech(r).return1yPct, print: v => pct(v, 0), signed: true },
  vs52h: { name: 'From year high', get: r => tech(r).priceVs52WeekHighPct, print: move },
  vs52l: { name: 'Above year low', get: r => tech(r).priceVs52WeekLowPct, print: move },
  high52: { name: 'Year high', get: r => tech(r).high52Week, print: v => inr(v) },
  low52: { name: 'Year low', get: r => tech(r).low52Week, print: v => inr(v) },
  sma20: { name: '20-day average', get: r => tech(r).sma20, print: v => inr(v) },
  sma50: { name: '50-day average', get: r => tech(r).sma50, print: v => inr(v) },
  sma200: { name: '200-day average', get: r => tech(r).sma200, print: v => inr(v) },
  ema20: { name: '20-day EMA', get: r => tech(r).ema20, print: v => inr(v) },
  atr: { name: 'Day’s range', get: r => tech(r).atr14, print: v => inr(v) },
  volume: { name: 'Volume', get: r => tech(r).latestVolume, print: amount },
  volx: { name: 'Against usual volume', get: r => tech(r).volumeRatio20, print: v => `${v.toFixed(1)}×` },
  gap: { name: 'Opening gap', get: r => tech(r).gapPct, print: move, signed: true },
};

/** Columns that are better small, so the first press sorts them upwards. */
export const LOW_FIRST = new Set(['pe', 'pb', 'de']);
/** Ratios that mean nothing below zero. */
export const POSITIVE = new Set(['pe', 'pb']);

export type TableRow = { sym: string; name: string; href: string; hue: HueName; n: Record<string, number | null | undefined> };

/** Fields of the market table under their column names. */
export const COLUMN_OF = { price: 'price', chg: 'change', mcap: 'mcap', pe: 'pe', pb: 'pb', roe: 'roe', de: 'de', yld: 'dy', pg: 'profg', r1m: 'ret1m', r1y: 'ret1y', rsi: 'rsi', offHigh: 'vs52h', off200: 'off200', vol: 'volx' } as const;

export const rowOfShare = (s: Share): TableRow => ({
  sym: s.sym,
  name: s.name,
  href: sharePath(s.sym),
  hue: hueOf(s),
  n: { price: s.price, change: s.chg, mcap: s.mcap, pe: s.pe, pb: s.pb, roe: s.roe, de: s.de, dy: s.yld, profg: s.pg, ret1m: s.r1m, ret1y: s.r1y, rsi: s.rsi, vs52h: s.offHigh, volx: s.vol },
});

export const rowOfScreen = (row: ScreenMetricRow): TableRow => ({
  sym: row.stock.symbol,
  name: shareName(row.stock.symbol, row.stock.name),
  href: `/stock/${encodeURIComponent(row.stock.ticker || `${row.stock.symbol}.NS`)}`,
  hue: hueForSector(row.sector),
  n: Object.fromEntries(Object.entries(COLUMNS).map(([id, column]) => [id, column.get(row)])),
});

/** Names of the server's table under their column names, for answers to a sentence or to SQL. */
const FROM_SQL: Record<string, string> = {
  price: 'price', change_pct: 'change', market_cap_cr: 'mcap', market_cap: 'mcap', trailing_pe: 'pe', forward_pe: 'pe', price_to_book: 'pb', roe: 'roe',
  debt_to_equity: 'de', dividend_yield: 'dy', revenue_growth: 'revg', profit_growth: 'profg', earnings_quarterly_growth: 'qeg', operating_margin: 'opm',
  profit_margin: 'npm', beta: 'beta', rsi14: 'rsi', mfi14: 'mfi', ret_1w: 'ret1w', ret_1m: 'ret1m', ret_3m: 'ret3m', ret_6m: 'ret6m', ret_1y: 'ret1y',
  high_52w: 'high52', low_52w: 'low52', sma20: 'sma20', sma50: 'sma50', sma200: 'sma200', ema20: 'ema20', atr14: 'atr', latest_volume: 'volume',
  volume_sma20: 'volume', vol_ratio: 'volx', gap_pct: 'gap',
};
export function columnsFromSql(names: string[] | undefined) {
  const ids = (names ?? []).map(name => FROM_SQL[name.toLowerCase()]).filter(Boolean);
  const out = [...new Set(['price', ...ids])];
  for (const id of ['pe', 'ret1y', 'mcap']) if (out.length < 5 && !out.includes(id)) out.push(id);
  return out.slice(0, 8);
}

const csvCell = (value: unknown) => {
  const text = value === null || value === undefined ? '' : String(value);
  // A leading =, + or @ would run as a formula in a spreadsheet.
  const safe = /^[=+@]/.test(text) ? `'${text}` : text;
  return /[",\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
};
export const csvOf = (rows: TableRow[], columns: string[]) =>
  [['Symbol', 'Name', ...columns.map(id => COLUMNS[id].name)], ...rows.map(row => [row.sym, row.name, ...columns.map(id => row.n[id])])].map(line => line.map(csvCell).join(',')).join('\r\n');
