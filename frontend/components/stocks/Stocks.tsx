'use client';

import { useSearchParams } from 'next/navigation';
import { useDeferredValue, useEffect, useMemo, useRef, useState } from 'react';
import useSWRImmutable from 'swr/immutable';

import { runSmartSearch, SECTOR_INFO } from '@/app/screens/screen-data';
import { SearchIcon } from '@/components/site/Icons';
import { Go } from '@/components/site/travel';
import { COLUMN_OF, columnsFromSql, fitting, rowOfScreen, rowOfShare, type TableRow } from '@/lib/columns';
import { takeCursor, typedEarly } from '@/lib/early';
import { find, sortShares, TRY } from '@/lib/find';
import { useMarket } from '@/lib/market-client';
import { inr, longDay } from '@/lib/ui';
import { SharesTable, type TableMemory } from './SharesTable';
import { SumGrid } from './SumGrid';

const MAIN = ['price', 'change', 'ret1m', 'ret1y', 'pe', 'pb', 'roe', 'dy', 'mcap'];
/** The same sorting for phones, where the table has no headings to press. */
const SORTS: Array<[string, string]> = [
  ['', 'Largest first'],
  ['change -1', 'Biggest rise'],
  ['change 1', 'Biggest fall'],
  ['ret1y -1', 'Best year'],
  ['pe 1', 'Lowest P/E'],
  ['pb 1', 'Lowest price to book'],
  ['roe -1', 'Highest ROE'],
  ['dy -1', 'Top dividend'],
];
const LARGEST = { key: 'mcap', dir: -1 } as const;

type Kept = { text: string; sector: string; table: TableMemory };
const TOP: TableMemory = { order: null, shown: 25 };
/** What you searched for, kept while you look at a share and come back. In the browser only: on the server it would be shared by everyone. */
let kept: Kept = { text: '', sector: '', table: TOP };
const keep = (part: Partial<Kept>) => {
  if (typeof window !== 'undefined') kept = { ...kept, ...part };
};

type Props = { first: TableRow[]; shares: number; asOf: string | null };
type Asked = { mode: 'auto' | 'sql'; prompt: string };

/** The page with what its address asks for: ?q= a search, ?sql= a query. */
export function StocksFromUrl(props: Props) {
  const params = useSearchParams();
  const [q, sql] = [params.get('q')?.trim() ?? '', params.get('sql')?.trim() ?? ''];
  return <Stocks key={`${q}|${sql}`} {...props} q={q} sql={sql} />;
}

/** All shares: one search box that takes a name or a plain sentence, and one table. */
export function Stocks({ first, shares, asOf, q = '', sql = '', still }: Props & { q?: string; sql?: string; still?: boolean }) {
  const [early] = useState(() => typedEarly('q'));
  // A search in the address starts afresh, unless it is the one you left.
  const [start] = useState<Kept>(() => (typeof window === 'undefined' || early?.text || sql || (q && q !== kept.text) ? { text: early?.text || q, sector: '', table: TOP } : kept));
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => keep(start), [start]);
  useEffect(() => {
    if (early?.focus) takeCursor(field.current);
  }, [early]);
  const [text, setText] = useState(start.text);
  const [sector, setSector] = useState(start.sector);
  const [chosen, setAsked] = useState<Asked | null | undefined>(sql ? { mode: 'sql', prompt: sql } : undefined);
  const [query, setQuery] = useState(sql);
  const { market, failed, retry } = useMarket();
  const day = market?.asOf ?? asOf;
  const typed = useDeferredValue(text.trim());
  const found = useMemo(() => (market && typed ? find(market, typed) : null), [market, typed]);
  /** Words the plain rules could not use: only the server can read such a sentence. */
  const unread = Boolean(found && ((found.kind === 'screen' && found.unread.length > 0) || (!found.rows.length && !found.others.length)));
  // A search that arrives in the address is answered in full straight away.
  const asked: Asked | null = chosen !== undefined ? chosen : q && unread ? { mode: 'auto', prompt: q } : null;
  const answer = useSWRImmutable(asked ? ['smart-search', asked.mode, asked.prompt] : null, () => runSmartSearch(asked!.prompt, asked!.mode), { shouldRetryOnError: false });

  const type = (value: string) => {
    setText(value);
    setAsked(null);
    keep({ text: value, table: TOP });
    if (failed) retry();
  };
  const pick = (value: string) => {
    setSector(value);
    keep({ sector: value, table: TOP });
  };

  const view = useMemo(() => {
    if (!market) return { rows: first, columns: MAIN, start: LARGEST, title: `${inr(shares, 0)} shares` };
    const inSector = <T extends { sec: string }>(rows: T[]) => (sector ? rows.filter(s => s.sec === sector) : rows);
    const label = SECTOR_INFO[sector]?.label.toLowerCase() ?? sector;
    if (!found) {
      const rows = sortShares(inSector([...market.shares]), 'mcap', -1).map(rowOfShare);
      return { rows, columns: MAIN, start: LARGEST, title: `${inr(rows.length, 0)} ${sector ? `${label} ` : ''}shares` };
    }
    const rows = inSector(found.rows).map(rowOfShare);
    const others = sector ? [] : found.others.map(o => ({ sym: `${o.sym}, ${o.exchange}`, name: o.name, href: `/stock/${encodeURIComponent(o.ticker)}`, hue: 'slate' as const, n: {} }));
    if (found.othersFirst) rows.unshift(...others);
    else rows.push(...others);
    const rule = found.kind === 'screen' ? found.columns.map(key => COLUMN_OF[key]).filter(id => id !== 'off200' && !['price', 'change', 'mcap'].includes(id)) : [];
    const columns = found.kind === 'screen' ? [...['price', 'change', ...rule, ...MAIN.filter(id => !['price', 'change', 'mcap', ...rule].includes(id))].slice(0, 7), 'mcap'] : MAIN;
    const sorted = found.sort ? COLUMN_OF[found.sort] : null;
    return {
      rows,
      columns,
      start: sorted && sorted !== 'off200' ? { key: sorted, dir: found.direction } : found.kind === 'screen' ? LARGEST : null,
      title: sector ? `${inr(rows.length, 0)} ${rows.length === 1 ? 'match' : 'matches'} in ${label}` : found.title,
    };
  }, [market, found, sector, first, shares]);

  return (
    <>
      <section className="wrap fd">
        <h1>Find a share</h1>
        <form
          className="ask"
          role="search"
          action="/screens"
          onSubmit={event => {
            event.preventDefault();
            (document.activeElement as HTMLElement | null)?.blur();
            if (text.trim() && (unread || !market)) setAsked({ mode: 'auto', prompt: text.trim() });
          }}
        >
          <label className="vh" htmlFor="q">
            Search shares
          </label>
          <SearchIcon />
          <input
            id="q"
            ref={field}
            name="q"
            type="text"
            autoComplete="off"
            spellCheck={false}
            enterKeyHint="search"
            placeholder="Name, sector or rule"
            value={text}
            onChange={event => type(event.target.value)}
            data-still={still}
          />
        </form>
        <div className="try">
          {TRY.map(example => (
            <button
              key={example}
              type="button"
              onClick={() => {
                type(example);
                pick('');
              }}
            >
              {example}
            </button>
          ))}
        </div>
        {asked?.mode === 'sql' && (
          <form
            className="sqlb"
            onSubmit={event => {
              event.preventDefault();
              if (query.trim()) setAsked({ mode: 'sql', prompt: query.trim() });
            }}
          >
            <label htmlFor="sql">The rules in SQL. It can only read the table stock_snapshot.</label>
            <textarea id="sql" rows={4} spellCheck={false} value={query} onChange={event => setQuery(event.target.value)} />
            <button type="submit" className="btn2" disabled={answer.isLoading}>
              Run it
            </button>
          </form>
        )}
      </section>
      <section className="wrap list" aria-busy={answer.isLoading}>
        {asked ? (
          <Answered asked={asked} answer={answer} />
        ) : (
          <>
            {typed && !market ? (
              <p className="none">{failed ? 'The list of shares did not load. Type again to retry.' : 'Loading the shares.'}</p>
            ) : (
              <SharesTable
                key={`${typed}|${sector}`}
                title={view.rows.length ? view.title : 'Nothing matches that'}
                tools={
                  <label className="sel">
                    <span>Sector</span>
                    <select value={sector} onChange={event => pick(event.target.value)}>
                      <option value="">All sectors</option>
                      {Object.entries(SECTOR_INFO).map(([id, { label }]) => (
                        <option key={id} value={id}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </label>
                }
                rows={view.rows}
                columns={view.columns}
                start={view.start}
                sorts={found ? [['', 'Best match'], ...SORTS.slice(1)] : SORTS}
                kept={typed === start.text && sector === start.sector ? start.table : TOP}
                onKeep={table => keep({ table })}
                empty={
                  <>
                    <p>Try a company name, a sector, or a rule such as “P/E under 12”.</p>
                    {typed && !sector && (
                      <button type="button" className="lk" onClick={() => setAsked({ mode: 'auto', prompt: typed })}>
                        Or let Bullseye read the whole sentence
                      </button>
                    )}
                  </>
                }
                file="bullseye-shares"
              />
            )}
            {unread && view.rows.length > 0 && (
              <p className="hint">
                This list leaves out “{found!.unread.join(' ')}”.{' '}
                <button type="button" className="lk" onClick={() => setAsked({ mode: 'auto', prompt: typed })}>
                  Read the whole sentence
                </button>
              </p>
            )}
            {day && <p className="note">Prices and ratios are from the close of {longDay(day)}.</p>}
          </>
        )}
      </section>
    </>
  );
}

/** The server's answer to a sentence or to SQL. */
function Answered({ asked, answer }: { asked: Asked; answer: { data?: Awaited<ReturnType<typeof runSmartSearch>>; error?: Error; isLoading: boolean; mutate: () => void } }) {
  const { data, error } = answer;
  const rows = useMemo(() => (data?.rows ?? []).map(rowOfScreen), [data]);
  if (!data && !error) return <p className="none">{asked.mode === 'sql' ? 'Running it.' : 'Reading your sentence. This takes a few seconds.'}</p>;
  if (error || data!.error || data!.mode === 'unavailable') {
    return (
      <div className="none">
        <p>{error?.message ?? data!.error ?? data!.answer ?? 'That did not work.'}</p>
        <button type="button" className="lk" onClick={() => answer.mutate()}>
          Try again
        </button>
      </div>
    );
  }
  const { explanation, summary, caveat, answer: said, generated_sql: sql, columns, table, more, as_of: day } = data!;
  return (
    <>
      {table ? (
        <>
          <div className="lh">
            <h2 aria-live="polite">{table.columns[0] === 'sector' ? 'By sector' : 'The numbers'}</h2>
          </div>
          <SumGrid table={table} />
        </>
      ) : rows.length > 0 || !said ? (
        <SharesTable
          key={asked.prompt}
          title={fitting(rows.length, more)}
          rows={rows}
          columns={columnsFromSql(columns)}
          empty={<p>{explanation ?? 'Try a looser rule.'}</p>}
          file="bullseye-search"
        />
      ) : (
        <p className="none">{said}</p>
      )}
      {(rows.length > 0 || table) && [...new Set([explanation, summary, caveat])].filter(Boolean).map(line => <p className="note" key={line}>{line}</p>)}
      <p className="note">
        {day ? `Prices and ratios are from the close of ${longDay(day)}. ` : ''}
        {sql && asked.mode === 'auto' && (
          <Go className="lk" href={`/screens?sql=${encodeURIComponent(sql)}`}>
            See or change the rules in SQL
          </Go>
        )}
      </p>
    </>
  );
}
