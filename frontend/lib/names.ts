import EVERYDAY from './everyday-names.json';
import type { Market, OtherShare, Share } from './market';

// Which companies a search means. What is typed is compared word by word with each company's
// code, its name, and what people call it: "zomato" is Eternal, "hul" is Hindustan Unilever.
// The server reads questions with the same list of such names (backend: share_finder.py).

const CALLED: Record<string, string[] | undefined> = EVERYDAY;
const JOINING = new Set(['&', 'and', 'of', 'the']);
/** Words that come with one share ("tcs share price"), and words that ask for several. */
const ONE = new Set(['bse', 'limited', 'ltd', 'nse', 'price', 'share', 'stock', 'today']);
const MANY = new Set(['companies', 'prices', 'shares', 'stocks']);

/** "J. K. Cement" is jk cement, "Dr. Reddy's" is dr reddys, and "L & T" is l&t. */
const wordsOf = (text: string) =>
  text
    .toLowerCase()
    .normalize('NFKD')
    .replace(/[\u0300-\u036f.'’]/g, '')
    .replace(/[^a-z0-9&]+/g, ' ')
    .replace(/\b([a-z]) (?:&|and) ([a-z])\b/g, '$1&$2')
    .replace(/\b([a-z]) (?=[a-z]\b)/g, '$1')
    .split(' ')
    .filter(word => word && !JOINING.has(word));

/** How well a company fits: its whole name, the beginning of it, its words, letters inside it, or a slip of the finger. */
const [WHOLE, BEGINS, WORDS, INSIDE, SLIP, NOT] = [0, 1, 2, 3, 4, 9];

type Entry<T> = { item: T; size: number; names: string[][] };
type Book = { shares: Array<Entry<Share>>; others: Array<Entry<OtherShare>> };
const books = new WeakMap<Market, Book>();

function bookOf(market: Market): Book {
  let book = books.get(market);
  if (!book) {
    const names = (sym: string, name: string, called: string[] = []) => [sym, name, ...called].map(wordsOf).filter(words => words.length);
    book = {
      shares: market.shares.map(item => ({ item, size: item.mcap ?? 0, names: names(item.sym, item.name, CALLED[item.sym]) })),
      // HAL is Hindustan Aeronautics here and Halliburton in New York.
      others: market.others.map(item => ({ item, size: 0, names: names(item.sym, item.name, market.by.has(item.sym) ? [] : CALLED[item.sym]) })),
    };
    books.set(market, book);
  }
  return book;
}

/** "Hospitals" is hospital, and "pharmaceuticals" is pharma. */
const same = (typed: string, word: string) => typed === word || typed === `${word}s` || (word === 'pharma' && typed.startsWith(word));

function fit(typed: string[], name: string[]): number {
  const last = typed.length - 1;
  if (last < name.length && typed.every((word, i) => (i < last ? name[i] === word : name[i].startsWith(word)))) {
    return last === name.length - 1 && name[last] === typed[last] ? WHOLE : BEGINS;
  }
  const [run, whole] = [typed.join(''), name.join('')];
  if (run.length > 3 && whole.startsWith(run)) return run === whole ? WHOLE : BEGINS; // "tatasteel"
  // More was typed than the name has: "tata consultancy services", "hdfc bank pe ratio".
  if (name.length > 1 && name.every((word, i) => typed[i] && same(typed[i], word))) return WORDS;
  return typed.every(word => name.some(other => other.startsWith(word) || same(word, other))) ? WORDS : NOT;
}

const inside = (typed: string[], name: string[]) => (typed.join('').length > 2 && name.join('').includes(typed.join('')) ? INSIDE : NOT);

/** The slips between two words: a letter wrong, missing or too many, or two changed over. */
function slips(a: string, b: string): number {
  let [before, row] = [[] as number[], Array.from({ length: b.length + 1 }, (_, i) => i)];
  for (let i = 1; i <= a.length; i += 1) {
    const next = [i];
    for (let j = 1; j <= b.length; j += 1) {
      next[j] = Math.min(row[j] + 1, next[j - 1] + 1, row[j - 1] + Number(a[i - 1] !== b[j - 1]));
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) next[j] = Math.min(next[j], before[j - 2] + 1);
    }
    [before, row] = [row, next];
  }
  return row[b.length];
}

const near = (typed: string, word: string) => {
  if (typed.length < 4 || typed[0] !== word[0]) return word === typed;
  const allowed = typed.length > 7 ? 2 : 1;
  return Math.abs(typed.length - word.length) <= allowed ? slips(typed, word) <= allowed : word.length > typed.length && slips(typed, word.slice(0, typed.length)) <= allowed;
};
const slip = (typed: string[], name: string[]) => (typed.every(word => name.some(other => near(word, other))) ? SLIP : NOT);

export type Named = { shares: Share[]; others: OtherShare[]; best: number; words: string[]; /** Only a share from abroad has exactly this name. */ othersFirst: boolean };

function matching(market: Market, words: string[], ranks: typeof fit): Named {
  const pick = <T extends Share | OtherShare>(entries: Array<Entry<T>>) =>
    entries
      .map(entry => ({ ...entry, rank: Math.min(...entry.names.map(name => ranks(words, name))) }))
      .filter(entry => entry.rank < NOT)
      .sort((a, b) => a.rank - b.rank || b.size - a.size || a.item.name.length - b.item.name.length);
  const [shares, others] = words.length ? [pick(bookOf(market).shares), pick(bookOf(market).others)] : [[], []];
  const [first, abroad] = [shares[0]?.rank ?? NOT, others[0]?.rank ?? NOT];
  return { shares: shares.map(s => s.item), others: others.map(o => o.item), best: Math.min(first, abroad), words, othersFirst: abroad < first };
}

/** The companies a search names, the best fit first. `ruled`: some of its words are also a rule ("bank", "cheap"). */
export function companiesIn(market: Market, text: string, ruled: boolean): Named {
  const words = wordsOf(text);
  const few = words.filter(word => !ONE.has(word) && (ruled || !MANY.has(word)));
  const [all, core] = [matching(market, words, fit), few.length < words.length ? matching(market, few, fit) : null];
  const found = core && core.best < all.best ? core : all;
  if (found.best < NOT || ruled) return found;
  const parts = matching(market, few, inside);
  return parts.best < NOT ? parts : matching(market, few, slip);
}

/** Whether a search that also reads as a rule means a company: "axis bank" does, "banks" and "oil stocks" do not. */
export const isName = (named: Named, text: string, unread: string[]) =>
  named.best === WHOLE ? named.words.length > 1 || wordsOf(text).length === 1 : named.words.length > 1 && (named.best === BEGINS || (named.best === WORDS && unread.length > 0));

export const isSlip = (named: Named) => named.best === SLIP;

/** The name of the one company that was found by a name which it does not show: "zomato" is Eternal. */
export function goesBy({ shares, others, words }: Named): string | null {
  const [only, second] = [...shares, ...others];
  if (!only || second) return null;
  const shown = `${only.sym} ${only.name}`.toLowerCase();
  return words.some(word => shown.includes(word)) ? null : only.name;
}
