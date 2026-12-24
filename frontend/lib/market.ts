import type { HueName } from './hues';
import { hueForSector } from './hues';
import { crore, inr, pct } from './ui';

// The market table: one row for each NSE share, refreshed after every session.
// The server builds it (lib/server/market.ts) and the browser gets it in a
// compact form, once, when a search box or the Stocks page needs it.

export const SHARE_FIELDS = [
  'sym', 'name', 'sector', 'price', 'chg', 'mcap', 'pe', 'pb', 'roe', 'de', 'yld', 'pg', 'r1m', 'r1y', 'rsi', 'offHigh', 'off200', 'vol',
] as const;

export type ShareNumber = 'price' | 'chg' | 'mcap' | 'pe' | 'pb' | 'roe' | 'de' | 'yld' | 'pg' | 'r1m' | 'r1y' | 'rsi' | 'offHigh' | 'off200' | 'vol';

export type Share = { sym: string; name: string; sec: string } & Record<ShareNumber, number | null>;

/** A share the table does not hold (listed in the US, or on the BSE only): name, page and exchange. */
export type OtherShare = { sym: string; name: string; ticker: string; exchange: string };

export type MarketFile = {
  /** The session most of the prices are from. */
  asOf: string | null;
  sectors: string[];
  rows: Array<Array<string | number | null>>;
  others: Array<[string, string, string, string]>;
};

export type Market = { asOf: string | null; shares: Share[]; by: Map<string, Share>; others: OtherShare[] };

export function openMarket(file: MarketFile): Market {
  const shares = file.rows.map(row => {
    const share = Object.fromEntries(SHARE_FIELDS.map((field, i) => [field, row[i]])) as unknown as Share & { sector?: number };
    share.sec = file.sectors[share.sector as number] || '';
    delete share.sector;
    return share as Share;
  });
  return {
    asOf: file.asOf,
    shares,
    by: new Map(shares.map(share => [share.sym, share])),
    others: file.others.map(([sym, name, ticker, exchange]) => ({ sym, name, ticker, exchange })),
  };
}

/** A share's own page. */
export const sharePath = (symbol: string, exchange = 'NSE') =>
  `/stock/${encodeURIComponent(exchange === 'NSE' ? `${symbol}.NS` : exchange === 'BSE' ? `${symbol}.BO` : symbol)}`;

export const hueOf = (share?: { sec: string } | null): HueName => hueForSector(share?.sec);

export const NUMBER_NAMES: Record<ShareNumber, string> = {
  price: 'Price',
  chg: 'Day',
  mcap: 'Market value',
  pe: 'P/E',
  pb: 'Price to book',
  roe: 'ROE',
  de: 'Debt to equity',
  yld: 'Dividend yield',
  pg: 'Profit growth',
  r1m: '1 month',
  r1y: '1 year',
  rsi: 'RSI',
  offHigh: 'From year high',
  off200: 'From 200-day avg',
  vol: 'Volume vs usual',
};

const PRINT: Record<ShareNumber, (v: number) => string> = {
  price: v => inr(v),
  chg: v => pct(v),
  mcap: v => crore(v),
  pe: v => v.toFixed(1),
  pb: v => v.toFixed(2),
  roe: v => `${Math.abs(v) < 1000 ? v.toFixed(1) : inr(v, 0)}%`,
  de: v => v.toFixed(2),
  yld: v => `${v.toFixed(2)}%`,
  pg: v => pct(v, 0),
  r1m: v => pct(v, 1),
  r1y: v => pct(v, 0),
  rsi: v => v.toFixed(0),
  offHigh: v => pct(v, 1),
  off200: v => pct(v, 1),
  vol: v => `${v.toFixed(1)}×`,
};

/** A number in its own format, or '' when the table does not have it. */
export const printNumber = (key: ShareNumber, value: number | null | undefined) =>
  typeof value === 'number' && Number.isFinite(value) ? PRINT[key](value) : '';
