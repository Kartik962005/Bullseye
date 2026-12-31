import 'server-only';

import { unstable_cache } from 'next/cache';

import { STOCKS } from '@/app/stocks';
import { hueOf, printNumber, type Market, type Share, type ShareNumber } from '@/lib/market';
import { shareName } from '@/lib/share-names';
import type { Compared, SharePage } from '@/lib/share-page';
import { crore } from '@/lib/ui';
import { getMarket } from './market';
import { getTonight } from './tonight';

const RATIOS: Array<[ShareNumber, string]> = [
  ['pe', 'Price to earnings'],
  ['pb', 'Price to book'],
  ['roe', 'Return on equity'],
  ['de', 'Debt to equity'],
  ['yld', 'Dividend yield'],
  ['pg', 'Profit growth'],
];
const MOVES: Array<[ShareNumber, string]> = [
  ['r1m', 'Last month'],
  ['r1y', 'Last year'],
  ['offHigh', 'Below its year high'],
  ['off200', 'Against its 200-day average'],
  ['rsi', 'RSI over 14 days'],
  ['vol', 'Volume against usual'],
];

/** How a sector is said before the word "shares". */
export const SECTOR_WORDS: Record<string, string> = {
  Industrials: 'industrial',
  'Consumer Cyclical': 'consumer',
  'Consumer Defensive': 'everyday-goods',
  'Basic Materials': 'materials',
  'Financial Services': 'financial',
  Healthcare: 'healthcare',
  Technology: 'technology',
  'Real Estate': 'property',
  'Communication Services': 'telecom and media',
  Energy: 'energy',
  Utilities: 'power and utility',
};

const ENOUGH = 5;
const has = (v: number | null): v is number => v !== null && Number.isFinite(v);

function compare(share: Share, group: Share[], keys: Array<[ShareNumber, string]>): Compared[] {
  return keys.flatMap(([key, name]) => {
    const own = share[key];
    if (!has(own)) return [];
    const values = group.map(s => s[key]).filter(has);
    // A company without a profit has no meaningful P/E to compare with.
    const sorted = (key === 'pe' ? values.filter(v => v > 0) : values).sort((a, b) => a - b);
    const enough = sorted.length >= ENOUGH;
    return {
      key,
      name,
      value: printNumber(key, own),
      rank: enough ? values.filter(v => v <= own).length / values.length : null,
      middle: enough ? printNumber(key, sorted[sorted.length >> 1]) : null,
    };
  });
}

/** Companies of the same sector, the nearest in size first. */
function near(share: Share, market: Market): Share[] {
  const size = Math.log(share.mcap || 1000);
  return market.shares
    .filter(s => s.sec === share.sec && s.sym !== share.sym && s.mcap)
    .sort((a, b) => Math.abs(Math.log(a.mcap!) - size) - Math.abs(Math.log(b.mcap!) - size))
    .slice(0, 5);
}

/** The list as it was at most ten minutes ago; the browser asks for the newest itself. */
const listNow = unstable_cache(() => getTonight(), ['tonight-on-share-pages-3'], { revalidate: 600 });
export const getTonightForShare = () => listNow().catch(() => null);

/** Everything the page shows about a share before the browser loads its chart; null if there is no such share. */
export async function getShare(address: string): Promise<SharePage | null> {
  const wanted = address.trim().toUpperCase();
  const symbol = wanted.replace(/\.(NS|BO)$/, '');
  const listed =
    STOCKS.find(s => s.ticker === wanted) ??
    STOCKS.find(s => s.symbol === symbol && s.exchange === 'NSE') ??
    STOCKS.find(s => s.symbol === symbol);
  const exchange = listed?.exchange ?? (wanted.endsWith('.BO') ? 'BSE' : 'NSE');
  const indian = exchange === 'NSE' || exchange === 'BSE';
  const [market, tonight] = await Promise.all([getMarket().catch(() => null), getTonightForShare()]);
  const share = indian ? market?.by.get(listed?.symbol ?? symbol) : undefined;
  if (!share && !listed) return null;

  // By NSE code: in New York, HAL is Halliburton.
  const call = indian ? tonight?.calls.find(c => c.symbol === (listed?.symbol ?? symbol)) : undefined;
  const page: SharePage = {
    ticker: listed?.ticker ?? `${symbol}.NS`,
    symbol: listed?.symbol ?? symbol,
    exchange,
    name: call?.name ?? share?.name ?? (indian ? shareName(listed?.symbol ?? symbol, listed?.name) : (listed?.name ?? symbol)),
    sector: call?.sector || share?.sec || '',
    // One of tonight's calls keeps the colour it has on the home page.
    hue: call?.hue ?? hueOf(share),
    currency: indian ? '₹' : '$',
    price: share?.price ?? null,
    change: share?.chg ?? null,
    asOf: market?.asOf ?? null,
    worth: share?.mcap ? crore(share.mcap) : null,
    group: null,
    moves: null,
    near: null,
  };
  if (!share || !market) return page;

  const group = share.sec ? market.shares.filter(s => s.sec === share.sec) : [];
  const ratios = compare(share, group.length ? group : market.shares, RATIOS);
  if (ratios.length > 1) page.group = { name: group.length ? (SECTOR_WORDS[share.sec] ?? share.sec) : '', size: group.length || market.shares.length, rows: ratios };
  page.moves = { size: market.shares.length, rows: compare(share, market.shares, MOVES) };
  if (group.length > 1) {
    page.near = {
      title: `More ${SECTOR_WORDS[share.sec] ?? share.sec} shares of its size`,
      shares: near(share, market).map(s => ({ sym: s.sym, name: s.name, hue: hueOf(s), price: s.price, change: s.chg })),
    };
  }
  return page;
}
