import 'server-only';

import { unstable_cache } from 'next/cache';

import { STOCKS } from '@/app/stocks';
import { openMarket, type Market, type MarketFile } from '@/lib/market';
import { shareName } from '@/lib/share-names';
import { fromBackend } from './backend';

// The nightly snapshot of the whole NSE. It is public data, so the server reads
// it straight from Supabase with the public key; if that fails it asks the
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

async function fromSupabase(): Promise<Raw[]> {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  if (!url || !key) throw new Error('Supabase is not configured');
  const page = async (start: number): Promise<Raw[]> => {
    const response = await fetch(
      `${url}/rest/v1/stock_snapshot?select=${Object.values(COLUMNS).join(',')}&order=symbol&limit=${PAGE}&offset=${start}`,
      // This header only: that is how Supabase's newer public keys are to be sent.
      { headers: { apikey: key }, cache: 'no-store', signal: AbortSignal.timeout(15000) },
    );
    if (!response.ok) throw new Error(`The market table answered ${response.status}`);
    return response.json();
  };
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
  const sectors = [...new Set(raw.map(row => String(row.sector ?? '')))].sort();
  const days = new Map<string, number>();
  const rows: MarketFile['rows'] = [];
  for (const row of raw) {
    const price = round(row.price, 2);
    if (price === null || price <= 0) continue;
    const day = String(row.latest_date ?? '').slice(0, 10);
    if (day) days.set(day, (days.get(day) ?? 0) + 1);
    const symbol = String(row.symbol);
    rows.push([
      symbol,
      shareName(symbol, row.name as string | null),
      sectors.indexOf(String(row.sector ?? '')),
      price,
      round(row.change_pct, 2),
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
      round(row.vol_ratio, 2),
    ]);
  }
  const known = new Set(rows.map(row => row[0]));
  const others = STOCKS.filter(stock => (stock.exchange === 'BSE' ? !known.has(stock.symbol) : stock.exchange !== 'NSE')).map(
    stock => [stock.symbol, shareName(stock.symbol, stock.name), stock.ticker, stock.exchange] as [string, string, string, string],
  );
  return { asOf: [...days].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null, sectors, rows, others };
}

/** Rebuilt at most every half hour; if a rebuild fails, the last good table stays. */
export const marketFile = unstable_cache(build, ['market-table-1'], { revalidate: 1800, tags: ['market'] });

let opened: { file: MarketFile; market: Market } | null = null;

export async function getMarket(): Promise<Market> {
  const file = await marketFile();
  if (opened?.file.asOf !== file.asOf || opened?.file.rows.length !== file.rows.length) opened = { file, market: openMarket(file) };
  return opened!.market;
}
