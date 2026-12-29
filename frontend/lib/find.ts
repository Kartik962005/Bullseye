import type { Market, OtherShare, Share, ShareNumber } from './market';
import { NUMBER_NAMES } from './market';
import { companiesIn, goesBy, isName, isSlip } from './names';
import { inr } from './ui';

// Search over the market table. A name or symbol finds the share (lib/names.ts), even if
// one of its words is a sector ("axis bank"); plain words ("banks below book value", "sasta
// aur accha IT stock") become filters. It runs in the browser as you type. Sentences it
// cannot read go to the server's smart search on the Stocks page.

type Test = (s: Share) => boolean;
const is = (sector: string): Test => s => s.sec === sector;
const num = (v: number | null): v is number => v !== null && Number.isFinite(v);

const WORDS: Array<[RegExp, Test, string]> = [
  [/\bbanks?\b/, s => s.sec === 'Financial Services' && /bank/i.test(s.name), 'banks'],
  [/\b(it|software|tech|technology)\b/, is('Technology'), 'technology shares'],
  [/\b(pharma|health|healthcare|hospitals?)\b/, is('Healthcare'), 'healthcare shares'],
  [/\b(auto|autos|cars?)\b/, s => s.sec === 'Consumer Cyclical' && /auto|motor|tyre|wheel|brake/i.test(s.name), 'auto shares'],
  [/\b(energy|oil|gas)\b/, is('Energy'), 'energy shares'],
  [/\b(power|utilit\w+)\b/, is('Utilities'), 'power shares'],
  [/\b(realty|real estate|property)\b/, is('Real Estate'), 'real-estate shares'],
  [/\b(steel|metals?|chemicals?|cement)\b/, is('Basic Materials'), 'materials shares'],
  [/\b(finance|financial|nbfc)\b/, is('Financial Services'), 'financial shares'],
  [/\b(telecom|media)\b/, is('Communication Services'), 'telecom and media shares'],
  [/\b(fmcg|consumer staples)\b/, is('Consumer Defensive'), 'everyday-goods shares'],
  [/\bsmall ?caps?\b/, s => num(s.mcap) && s.mcap >= 500 && s.mcap < 30000, 'small companies'],
  [/\bmid ?caps?\b/, s => num(s.mcap) && s.mcap >= 30000 && s.mcap < 100000, 'mid-size companies'],
  [/\blarge ?caps?\b/, s => num(s.mcap) && s.mcap >= 100000, 'large companies'],
];

const RULES: Array<[RegExp, Test, ShareNumber, 1 | -1, string]> = [
  [/(below|under) book( value)?|price to book (below|under) ?1/, s => num(s.pb) && s.pb > 0 && s.pb < 1, 'pb', 1, 'below book value'],
  [/\b(dividends?|yields?)\b/, s => num(s.yld) && s.yld >= 2, 'yld', -1, 'paying 2% or more in dividends'],
  [/debt.?free|no debt|zero debt/, s => num(s.de) && s.de < 0.05, 'roe', -1, 'with almost no debt'],
  [/low debt/, s => num(s.de) && s.de < 0.3, 'de', 1, 'with low debt'],
  [/oversold/, s => num(s.rsi) && s.rsi < 30, 'rsi', 1, 'oversold (RSI under 30)'],
  [/overbought/, s => num(s.rsi) && s.rsi > 70, 'rsi', -1, 'overbought (RSI over 70)'],
  [/\b(near|at|close to)? ?(their|its|the|a)? ?(52.?week|year) high|\b(near|new) high/, s => num(s.offHigh) && s.offHigh > -3, 'offHigh', -1, 'within 3% of their year high'],
  [/\b(fell|losers?|falling|gir[aei]?|girne)\b/, s => num(s.chg) && s.chg < 0, 'chg', 1, 'that fell the most'],
  [/\b(gainers?|rose|rising)\b/, s => num(s.chg) && s.chg > 0, 'chg', -1, 'that rose the most'],
  [/\b(best|top|1.?year)\b/, s => num(s.r1y), 'r1y', -1, 'by one-year return'],
  [/\b(cheap|sast[aei]|(?<!book )value)\b/, s => num(s.pe) && s.pe > 0 && s.pe < 18, 'pe', 1, 'with a P/E under 18'],
  [/\b(good|quality|ach+a|acch[aei]|profitable)\b/, s => num(s.roe) && s.roe >= 15, 'roe', -1, 'earning 15% or more on equity'],
];

const COMPARE = /(p\/?e|p\/?b|roe|rsi)\s*(?:is |of |ratio )?(below|under|less than|<|above|over|more than|>)\s*(\d+\.?\d*)/g;
const COMPARED: Record<string, ShareNumber> = { pe: 'pe', 'p/e': 'pe', pb: 'pb', 'p/b': 'pb', roe: 'roe', rsi: 'rsi' };

export type Found = {
  title: string;
  rows: Share[];
  /** The numbers worth a column beside the names. */
  columns: ShareNumber[];
  /** A company name, or a rule that filters the whole market. */
  kind: 'name' | 'screen';
  /** Matches outside the table (US and BSE-only shares), and whether they fit the name better. */
  others: OtherShare[];
  othersFirst: boolean;
  sort: ShareNumber | null;
  direction: 1 | -1;
  /** Words no rule used; a sentence that has them needs the server to read it. */
  unread: string[];
};

/** Words that change nothing in a search. */
const FILLER = new Set('a an all and any are at aur best by company companies equity find for from get give hai have having high in indian is it its ka ke ki list low me more nse of on or over per please return share shares show stock stocks than that the their them these to top under wala wale wali which who with above below less cent percent cr crore'.split(' '));

export const TRY = ['Banks below book value', 'Sasta aur accha IT stock', 'Dividend above 2%, low debt', 'Near their year high', 'Oversold large caps', 'Pharma with ROE over 20'];

export function find(market: Market, query: string): Found | null {
  const typed = query.trim();
  if (!typed) return null;
  const text = ` ${typed.toLowerCase()} `;
  const tests: Test[] = [];
  const said: string[] = [];
  const columns: ShareNumber[] = [];
  let rest = text;
  let who = 'shares';
  let sort: ShareNumber | null = null;
  let direction: 1 | -1 = -1;

  for (const [pattern, test, name] of WORDS) {
    if (!pattern.test(text)) continue;
    tests.push(test);
    who = name;
    rest = rest.replace(pattern, ' ');
  }
  for (const [pattern, test, key, dir, name] of RULES) {
    if (!pattern.test(text)) continue;
    rest = rest.replace(new RegExp(pattern.source, 'g'), ' ');
    // In "top gainers" the first word asks for nothing more.
    if (key === 'r1y' && said.length && !/year/.test(text)) continue;
    tests.push(test);
    said.push(name);
    columns.push(key);
    if (!sort) [sort, direction] = [key, dir];
  }
  for (const match of text.matchAll(COMPARE)) {
    const key = COMPARED[match[1]];
    const under = /below|under|less|</.test(match[2]);
    const limit = Number(match[3]);
    tests.push(s => {
      const v = s[key];
      return num(v) && (under ? v > 0 && v < limit : v > limit);
    });
    said.push(`with ${NUMBER_NAMES[key]} ${under ? 'under' : 'over'} ${limit}`);
    if (columns.includes(key)) columns.splice(columns.indexOf(key), 1);
    columns.unshift(key);
    [sort, direction] = [key, under ? 1 : -1];
    rest = rest.replace(match[0], ' ');
  }
  // "Dividend above 2%" is what the dividend rule already means.
  if (columns.includes('yld')) rest = rest.replace(/(above|over|more than)\s*2\s*(%|percent)/, ' ');
  const unread = (rest.match(/[a-z]+|\d+(\.\d+)?/g) ?? []).filter(part => part.length > 1 && !FILLER.has(part));

  const named = companiesIn(market, typed, tests.length > 0);
  if (!tests.length || isName(named, typed, unread)) {
    const count = named.shares.length + named.others.length;
    const other = goesBy(named);
    const title = isSlip(named)
      ? `Nothing is called “${typed}”. The closest:`
      : other
        ? `“${named.words.join(' ')}” is ${other}`
        : `${inr(count, 0)} ${count === 1 ? 'match' : 'matches'} for “${typed}”`;
    return {
      title: count ? title : '',
      rows: named.shares,
      others: named.others,
      othersFirst: named.othersFirst,
      columns: ['chg', 'pe', 'mcap'],
      kind: 'name',
      sort: null,
      direction,
      unread: [],
    };
  }

  const rows = market.shares.filter(s => tests.every(test => test(s)));
  sortShares(rows, sort ?? 'mcap', sort ? direction : -1);
  return {
    title: `${inr(rows.length, 0)} ${who} ${said.join(', ')}`.trim(),
    rows,
    others: [],
    othersFirst: false,
    columns: [...new Set<ShareNumber>([...columns, 'pe', 'roe', 'mcap'])].slice(0, 3),
    kind: 'screen',
    sort,
    direction,
    unread,
  };
}

/** Sorts in place; shares without the number go last either way. */
export function sortShares(rows: Share[], key: ShareNumber | 'name', direction: 1 | -1) {
  return rows.sort((a, b) => {
    if (key === 'name') return a.name.localeCompare(b.name) * direction;
    const [x, y] = [a[key], b[key]];
    if (!num(x) || !num(y)) return Number(num(y)) - Number(num(x));
    return (x - y) * direction;
  });
}
