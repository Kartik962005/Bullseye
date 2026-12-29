import 'server-only';

import { revalidateTag, unstable_cache } from 'next/cache';

import { STOCKS } from '@/app/stocks';
import { openMarket, type Market, type MarketFile } from '@/lib/market';
import { shareName } from '@/lib/share-names';
import { fromBackend } from './backend';

// The table of the whole NSE after each session. It is public data, so the server
// reads it straight from Supabase with the public key; if that fails it asks the
// backend, which reads the same table.

const COLUMNS = {
  symbol: 'symbol',
  name: 'name',
  sector: 'sector',
  price: 'price',
  change: 'change_pct',
  value: 'market_cap_cr',
  pe: 'trailing_pe',
  pb: 'price_to_book',
  roe: 'roe',
  debt: 'debt_to_equity',
  yield: 'dividend_yield',
  growth: 'profit_growth',
  month: 'ret_1m',
  year: 'ret_1y',
  rsi: 'rsi14',
  high: 'high_52w',
  average: 'sma200',
  volume: 'vol_ratio',
  day: 'latest_date',
} as const;
type Raw = Record<(typeof COLUMNS)[keyof typeof COLUMNS], string | number | null>;

const PAGE = 1000;

async function ask<T>(query: string): Promise<T[]> {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  if (!url || !key) throw new Error('Supabase is not configured');
  // This header only: that is how Supabase's newer public keys are to be sent.
  const response = await fetch(`${url}/rest/v1/stock_snapshot?${query}`, { headers: { apikey: key }, cache: 'no-store', signal: AbortSignal.timeout(15000) });
  if (!response.ok) throw new Error(`The market table answered ${response.status}`);
  return response.json();
}

/** When a price in the table was last written. */
const writtenAt = async () => (await ask<{ updated_at: string }>('select=updated_at&order=updated_at.desc&limit=1'))[0]?.updated_at;

async function fromSupabase(): Promise<Raw[]> {
  const page = (start: number) => ask<Raw>(`select=${Object.values(COLUMNS).join(',')}&order=symbol&limit=${PAGE}&offset=${start}`);
  const rows = (await Promise.all([page(0), page(PAGE), page(PAGE * 2)])).flat();
  for (let start = PAGE * 3; rows.length === start; start += PAGE) rows.push(...(await page(start)));
  return rows;
}

/** The same table through the screener, 300 rows at a time. Aliases keep its answer small. */
async function fromScreener(): Promise<Raw[]> {
  const names = Object.values(COLUMNS);
  const rows: Raw[] = [];
  for (let start = 0; start < 6000; start += 300) {
    const sql = `SELECT ${names.map((name, i) => `${name} AS c${i}`).join(', ')} FROM stock_snapshot ORDER BY symbol LIMIT 300 OFFSET ${start}`;
    const answer = await fromBackend<{ table?: { rows?: Array<Record<string, string | number | null>> } }>('/api/v1/screener/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sql }),
      cache: 'no-store',
    });
    const page = answer.table?.rows ?? [];
    rows.push(...page.map(row => Object.fromEntries(names.map((name, i) => [name, row[`c${i}`] ?? null])) as Raw));
    if (page.length < 300) break;
  }
  return rows;
}

const round = (value: unknown, digits: number) => {
  const v = typeof value === 'string' ? Number(value) : value;
  return typeof v === 'number' && Number.isFinite(v) ? Number(v.toFixed(digits)) : null;
};

/** A share without a price for so long is suspended, merged into another, or listed under a new code. */
const GONE_AFTER_DAYS = 14;
/** The code of each NSE company that changed it, by the one it had. */
const NEW_CODE = new Map(STOCKS.flatMap(stock => (stock.was && stock.exchange === 'NSE' ? [[stock.was, stock.symbol] as const] : [])));

/** The shares with a price, as they are on the table's newest day (the backend reads it the same way: stock_snapshot_service).
 *  Yahoo keeps an old code going for weeks, a day behind the new one. The few shares that did not trade on the
 *  last day stay; their change and volume are of another day and count as unknown. */
function tradingNow(raw: Raw[]) {
  const priced = raw.flatMap(row => {
    const price = round(row.price, 2);
    return price !== null && price > 0 ? { row, price, symbol: String(row.symbol), day: String(row.latest_date ?? '').slice(0, 10) } : [];
  });
  const days = new Map<string, number>();
  for (const { day } of priced) if (day) days.set(day, (days.get(day) ?? 0) + 1);
  const asOf = [...days].sort((a, b) => b[1] - a[1] || b[0].localeCompare(a[0]))[0]?.[0] ?? null;
  const oldest = asOf ? new Date(Date.parse(asOf) - GONE_AFTER_DAYS * 86_400_000).toISOString().slice(0, 10) : '';
  const here = new Set(priced.map(({ symbol }) => symbol));
  const shares = priced.filter(({ symbol, day }) => day >= oldest && !here.has(NEW_CODE.get(symbol) ?? '')).map(share => ({ ...share, late: asOf !== null && share.day < asOf }));
  return { asOf, shares };
}

const away = (price: number | null, from: unknown) => {
  const base = Number(from);
  return price !== null && base > 0 ? round((price / base - 1) * 100, 1) : null;
};

async function build(): Promise<MarketFile> {
  const raw = await fromSupabase().catch(error => {
    console.error('[market] reading Supabase failed, asking the backend:', error);
    return fromScreener();
  });
  if (raw.length < 500) throw new Error(`The market table came back with only ${raw.length} shares`);
  const { asOf, shares } = tradingNow(raw);
  const sectors = [...new Set(shares.map(({ row }) => String(row.sector ?? '')))].sort();
  const rows: MarketFile['rows'] = shares.map(({ row, price, symbol, late }) => [
    symbol,
    shareName(symbol, row.name as string | null),
    sectors.indexOf(String(row.sector ?? '')),
    price,
    late ? null : round(row.change_pct, 2),
    round(row.market_cap_cr, 0),
    round(row.trailing_pe, 1),
    round(row.price_to_book, 2),
    round(row.roe, 1),
    round(row.debt_to_equity, 2),
    round(row.dividend_yield, 2),
    round(row.profit_growth, 1),
    round(row.ret_1m, 1),
    round(row.ret_1y, 1),
    round(row.rsi14, 0),
    away(price, row.high_52w),
    away(price, row.sma200),
    late ? null : round(row.vol_ratio, 2),
  ]);
  const known = new Set(rows.map(row => row[0]));
  // The everyday names in shareName go by NSE code; in New York, HAL is Halliburton.
  const others = STOCKS.filter(stock => (stock.exchange === 'BSE' ? !known.has(stock.symbol) : stock.exchange !== 'NSE')).map(
    stock => [stock.symbol, stock.exchange === 'BSE' ? shareName(stock.symbol, stock.name) : stock.name, stock.ticker, stock.exchange] as [string, string, string, string],
  );
  return { asOf, sectors, rows, others };
}

async function copy() {
  // The time first, so that it never claims more than the rows show.
  const written = await writtenAt().catch(() => undefined);
  return { written, file: await build(), made: Date.now() };
}
// Next names a copy after the function's own text, which is a different one in every page's
// bundle: each page had a copy of its own, and one could be a day behind another.
copy.toString = () => 'market';

/** The one copy behind every page: made again every half hour, and at once when the backend has
 *  written the table (refreshMarket). If a half-hourly one fails, the last good copy stays. */
const kept = unstable_cache(copy, ['market-table-3'], { revalidate: 1800, tags: ['market'] });

export const marketFile = async (): Promise<MarketFile> => (await kept()).file;

let opened: { made: number; market: Market } | null = null;

export async function getMarket(): Promise<Market> {
  const { file, made } = await kept();
  if (opened?.made !== made) opened = { made, market: openMarket(file) };
  return opened.market;
}

/** Throws the copy away, and with it every page made from it, if the table has changed since.
 *  A company's own figures change without a new time, so an equal time counts for ten minutes only. */
export async function refreshMarket(): Promise<boolean> {
  const [now, written] = await Promise.all([kept(), writtenAt()]);
  if (written === now.written && Date.now() - now.made < 10 * 60_000) return false;
  revalidateTag('market', { expire: 0 });
  return true;
}
