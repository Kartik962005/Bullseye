'use client';

import { useMemo, useRef, useState, type ReactNode } from 'react';

import { Named } from '@/components/site/ShareRow';
import { Go, useTravel } from '@/components/site/travel';
import { COLUMNS, csvOf, LOW_FIRST, POSITIVE, type TableRow } from '@/lib/columns';
import { hueStyle } from '@/lib/hues';

export type Order = { key: string; dir: 1 | -1 };
/** What a table keeps while you look at a share and come back. */
export type TableMemory = { order: Order | null; shown: number };

const STEP = 25;
const WIDTH: Record<string, number> = { price: 8.4, change: 7.2, pe: 6.2, roe: 7, de: 11, pb: 10.8, dy: 8.4, ret1m: 9.2, ret1y: 8.4, rsi: 6, mcap: 13.6, volume: 11, volx: 14, opm: 13, high52: 10, low52: 10 };
const widthOf = (id: string) => WIDTH[id] ?? 11.5;
const signOf = (v: number) => (Number(v.toFixed(2)) === 0 ? '' : v > 0 ? ' up' : ' dn');

export function SharesTable({
  level = 2,
  title,
  tools,
  rows,
  columns,
  start = null,
  sorts,
  kept,
  onKeep,
  empty,
  file,
}: {
  /** The rank of its heading on the page. */
  level?: 2 | 3;
  title: ReactNode;
  tools?: ReactNode;
  /** In the order they arrive; `start` names the column that order follows, if any. */
  rows: TableRow[];
  columns: string[];
  start?: Order | null;
  /** The choices of the sort menu on phones, where the headings are not shown. */
  sorts?: Array<[string, string]>;
  /** Where the table was left, and who is told when that changes. */
  kept?: TableMemory;
  onKeep?: (memory: TableMemory) => void;
  empty: ReactNode;
  /** Name of the CSV file; without one there is none to download. */
  file?: string;
}) {
  const [order, setOrder] = useState<Order | null>(kept?.order ?? null);
  const [shown, setShown] = useState(kept?.shown ?? STEP);
  const body = useRef<HTMLTableSectionElement>(null);
  const travel = useTravel();
  const Heading = level === 3 ? 'h3' : 'h2';
  const now = order ?? start;
  // Every column gets room for its longest value; the name takes what is left.
  const weight = columns.reduce((sum, id) => sum + widthOf(id), 0);
  const name = Math.max(24, 100 - weight * 1.02);

  const sorted = useMemo(() => {
    if (!order) return rows;
    const value = (row: TableRow) => {
      const v = row.n[order.key];
      return typeof v !== 'number' || !Number.isFinite(v) || (POSITIVE.has(order.key) && v <= 0) ? null : v;
    };
    // Shares without the number go last either way.
    return [...rows].sort((a, b) => {
      const [x, y] = [value(a), value(b)];
      return x === null ? (y === null ? 0 : 1) : y === null ? -1 : (x - y) * order.dir;
    });
  }, [rows, order]);

  const sort = (next: Order | null) => {
    setOrder(next);
    setShown(STEP);
    onKeep?.({ order: next, shown: STEP });
  };
  const press = (key: string) => sort({ key, dir: now?.key === key ? (now.dir === 1 ? -1 : 1) : LOW_FIRST.has(key) ? 1 : -1 });
  const more = () => {
    const from = shown;
    setShown(from + STEP);
    onKeep?.({ order, shown: from + STEP });
    requestAnimationFrame(() => body.current?.querySelectorAll<HTMLElement>('.sn')[from]?.focus({ preventScroll: true }));
  };
  const download = () => {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([`\ufeff${csvOf(sorted, columns)}`], { type: 'text/csv;charset=utf-8' }));
    link.download = `${file}.csv`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };

  // On a phone each row shows the price and one more number: the one the list is about.
  const main = now && now.key !== 'price' && now.key !== 'mcap' && columns.includes(now.key) ? now.key : columns.includes('change') ? 'change' : (columns.find(id => id !== 'price') ?? '');
  const choices = sorts ?? [['', 'As listed'] as [string, string], ...columns.map(id => [`${id} ${LOW_FIRST.has(id) ? 1 : -1}`, COLUMNS[id].name] as [string, string])];

  return (
    <>
      <div className="lh">
        <Heading aria-live="polite">{title}</Heading>
        <div className="sels">
          {tools}
          {rows.length > 1 && (
            <label className="sel srt">
              <span>Sort</span>
              <select
                value={order ? `${order.key} ${order.dir}` : ''}
                onChange={event => {
                  const [key, dir] = event.target.value.split(' ');
                  sort(key ? { key, dir: dir === '1' ? 1 : -1 } : null);
                }}
              >
                {order && !choices.some(([value]) => value === `${order.key} ${order.dir}`) && <option value={`${order.key} ${order.dir}`}>{COLUMNS[order.key].name}</option>}
                {choices.map(([value, name]) => (
                  <option key={value} value={value}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
      </div>
      {!rows.length ? (
        <div className="none">{empty}</div>
      ) : (
        <>
          <table className="tb">
            <thead>
              <tr>
                <th scope="col" style={{ width: `${name}%` }}>
                  Share
                </th>
                {columns.map(id => (
                  <th key={id} scope="col" className={`k-${id}`} style={{ width: `${(widthOf(id) / weight) * (100 - name)}%` }} aria-sort={now?.key === id ? (now.dir < 0 ? 'descending' : 'ascending') : undefined}>
                    <button type="button" onClick={() => press(id)}>
                      <svg viewBox="0 0 12 12" aria-hidden="true">
                        <path d="M6 1.8v8.2M2.6 6.8L6 10.2l3.4-3.4" />
                      </svg>
                      {COLUMNS[id].name}
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody ref={body}>
              {sorted.slice(0, shown).map(row => (
                <tr
                  key={row.href}
                  onClick={event => {
                    if (!(event.target as Element).closest('a') && !window.getSelection()?.toString()) travel(row.href, event);
                  }}
                >
                  <th scope="row">
                    <Go className="sn" href={row.href} prefetch={false}>
                      <span className="pt" style={hueStyle(row.hue)} />
                      <span className="nm">
                        <Named name={row.name} sym={row.sym} />
                      </span>
                    </Go>
                  </th>
                  {columns.map(id => {
                    const value = row.n[id];
                    const has = typeof value === 'number' && Number.isFinite(value);
                    return (
                      <td key={id} className={`k-${id}${id === main ? ' main' : ''}${has && COLUMNS[id].signed ? signOf(value) : ''}`} data-label={id === main && id !== 'change' && has ? COLUMNS[id].name : undefined}>
                        {has ? COLUMNS[id].print(value) : ''}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          <div className="mrs">
            {rows.length > shown && (
              <button type="button" className="mr" onClick={more}>
                Show {Math.min(STEP, rows.length - shown)} more
              </button>
            )}
            {file && (
              <button type="button" className="lk" onClick={download}>
                Download all {rows.length === 1 ? 'of it' : rows.length.toLocaleString('en-IN')} as CSV
              </button>
            )}
          </div>
        </>
      )}
    </>
  );
}
