'use client';

import { Fragment, useEffect, useRef, useState, type CSSProperties } from 'react';
import useSWR from 'swr';

import { fetcher } from '@/lib/api';
import { pct } from '@/lib/ui';

type Table = { columns: string[]; rows: Array<{ label: string; values: Array<number | null> }> };
type Fundamentals = { statements?: Record<string, Table | undefined>; company?: { description?: string | null } };

const KINDS = [
  { id: 'quarterly_results', name: 'Quarters', per: 'quarter' },
  { id: 'profit_and_loss', name: 'Years', per: 'year' },
  { id: 'balance_sheet', name: 'Balance sheet', per: 'year' },
  { id: 'cash_flow', name: 'Cash', per: 'year' },
] as const;

/** Accounting words from the data source, in plainer ones. */
const WORDS: Record<string, string> = {
  'Total Revenue': 'Revenue',
  'Operating Revenue': 'Revenue',
  'Cost Of Revenue': 'Cost of what it sold',
  'Gross Profit': 'Gross profit',
  'Net Interest Income': 'Net interest income',
  'Interest Income': 'Interest income',
  'Operating Expense': 'Running costs',
  'Selling General And Administration': 'Selling and office costs',
  'Operating Income': 'Operating profit',
  EBITDA: 'EBITDA',
  'Normalized EBITDA': 'EBITDA',
  'Interest Expense': 'Interest paid',
  'Pretax Income': 'Profit before tax',
  'Tax Provision': 'Tax',
  'Net Income': 'Net profit',
  'Diluted EPS': 'Earnings per share',
  'Total Assets': 'Everything it owns',
  'Current Assets': 'Can be turned to cash in a year',
  'Cash And Cash Equivalents': 'Cash in hand',
  'Net PPE': 'Land, buildings and machines',
  'Total Liabilities Net Minority Interest': 'Everything it owes',
  'Current Liabilities': 'Must be paid within a year',
  'Total Debt': 'Debt',
  'Net Debt': 'Debt after cash',
  'Stockholders Equity': 'What belongs to shareholders',
  'Retained Earnings': 'Profits kept in the company',
  'Working Capital': 'Working capital',
  'Operating Cash Flow': 'Cash from its business',
  'Investing Cash Flow': 'Cash into investments',
  'Financing Cash Flow': 'Cash from lenders and owners',
  'Capital Expenditure': 'Spent on plants and machines',
  'Free Cash Flow': 'Free cash flow',
  'Cash Dividends Paid': 'Dividends paid',
  'Issuance Of Debt': 'New loans',
  'Repayment Of Debt': 'Loans paid back',
  'End Cash Position': 'Cash at the end',
};
/** Lines without a plainer name keep theirs, in sentence case. */
const named = (label: string) => WORDS[label] ?? label.split(' ').map((word, i) => (i && !/^[A-Z&]{2,}$/.test(word) ? word.toLowerCase() : word)).join(' ');

/** Whole amounts are in crore for Indian companies and in millions for US ones; per-share numbers stay as they are. */
function cell(value: number | null, dollars: boolean) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '–';
  const whole = Math.abs(value) >= 1e5;
  const size = whole ? value / (dollars ? 1e6 : 1e7) : value;
  const digits = !whole || (Math.abs(size) < 100 && Math.abs(size - Math.round(size)) > 0.004) ? 2 : 0;
  return size.toLocaleString(dollars ? 'en-US' : 'en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits }).replace('-', '−');
}

/** Lines where a minus is a bad thing, so that a bigger number is not a better one. */
const PROFITS = new Set(['Gross Profit', 'Operating Income', 'EBITDA', 'Normalized EBITDA', 'Pretax Income', 'Net Income', 'Diluted EPS']);
const BALANCES = new Set(['Retained Earnings', 'Stockholders Equity', 'Working Capital', 'Operating Cash Flow', 'Free Cash Flow']);

/** How a line moved from the period before. */
function moved(label: string, now: number | null, before: number | null) {
  if (typeof now !== 'number' || typeof before !== 'number' || !before) return '–';
  const size = Math.abs(now) / Math.abs(before) - 1;
  const digits = Math.abs(size) >= 1 ? 0 : 1;
  const sides = PROFITS.has(label) ? ['profit', 'loss'] : BALANCES.has(label) ? ['plus', 'minus'] : null;
  if (now * before > 0 && !(now < 0 && sides)) return pct(size * 100, digits);
  if (!sides) return '–';
  if (now * before <= 0) return `to a ${now >= 0 ? sides[0] : sides[1]}`;
  return size >= 1 ? `${Math.round(size + 1)}× worse` : `${Math.abs(size * 100).toFixed(0)}% ${size > 0 ? 'worse' : 'better'}`;
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** "Sep 2026" as a count of months, to see how far apart two columns are. */
const monthOf = (column = '') => Number(column.slice(-4)) * 12 + MONTHS.indexOf(column.slice(0, 3));

export function ShareStatements({ ticker, dollars }: { ticker: string; dollars: boolean }) {
  const { data, error, mutate } = useSWR<Fundamentals>(`/api/v1/fundamentals/${encodeURIComponent(ticker)}`, fetcher, { revalidateOnFocus: false, dedupingInterval: 60 * 60_000, errorRetryCount: 2 });
  const newest = (id: string) => monthOf(data?.statements?.[id]?.columns?.[0]);
  // Some companies' quarters stopped arriving long ago. A table older than the last year's accounts is left out.
  const kinds = KINDS.filter(kind => data?.statements?.[kind.id]?.rows?.length && !(kind.per === 'quarter' && newest(kind.id) < newest('profit_and_loss')));
  const [picked, setPicked] = useState<string | null>(null);
  const kind = kinds.find(k => k.id === picked) ?? kinds[0];
  const root = useRef<HTMLElement>(null);

  // Old links to a share's Financials tab come straight here.
  const shown = Boolean(kind);
  useEffect(() => {
    if (shown && new URLSearchParams(window.location.search).get('view') === 'details') root.current?.scrollIntoView({ block: 'start' });
  }, [shown]);

  if (!kind) {
    // An answer without accounts leaves no trace; until there is one, the place is kept so that nothing jumps.
    if (data) return null;
    return (
      <section className="wrap rat" ref={root} id="accounts">
        <h2>The company’s accounts</h2>
        <p className="late" aria-live="polite">
          {error ? 'They did not load. ' : 'Loading the accounts.'}
          {error && (
            <button type="button" className="lk" onClick={() => void mutate()}>
              Try again
            </button>
          )}
        </p>
      </section>
    );
  }
  const table = data!.statements![kind.id]!;
  const columns = table.columns.slice(0, 5);
  // A period can be missing; then the two newest columns say nothing about one step.
  const compared = monthOf(columns[0]) - monthOf(columns[1]) === (kind.per === 'quarter' ? 3 : 12);
  // Lakhs of crores need wider columns, or a minus sign slides under the names.
  const long = table.rows.some(row => row.values.slice(0, 5).some(value => cell(value ?? null, dollars).length > 8));
  return (
    <section className="wrap rat" ref={root} id="accounts">
      <h2>The company’s accounts</h2>
      <div className="who tabs2" role="radiogroup" aria-label="Statement">
        {kinds.map((k, i) => (
          <button
            key={k.id}
            type="button"
            role="radio"
            aria-checked={k === kind}
            tabIndex={k === kind ? 0 : -1}
            onClick={() => setPicked(k.id)}
            onKeyDown={event => {
              const next = kinds[i + ({ ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key] ?? 0)];
              if (!next || next === k) return;
              event.preventDefault();
              setPicked(next.id);
              (event.currentTarget.parentElement!.children[kinds.indexOf(next)] as HTMLElement).focus();
            }}
          >
            {k.name}
            <i />
          </button>
        ))}
      </div>
      <div
        className={long ? 'fin long' : 'fin'}
        key={kind.id}
        tabIndex={0}
        role="region"
        aria-label={`${kind.name}, scrolls sideways`}
        style={{ '--n': columns.length + Number(compared) } as CSSProperties}
        onScroll={event => event.currentTarget.classList.toggle('moved', event.currentTarget.scrollLeft > 2)}
      >
        <table>
          <thead>
            <tr>
              <th scope="col">{dollars ? 'Million dollars' : '₹ crore'}</th>
              {columns.map((column, i) => (
                <Fragment key={column}>
                  <th scope="col">{column}</th>
                  {!i && compared && <th scope="col">Change</th>}
                </Fragment>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.rows.map(row => (
              <tr key={row.label}>
                <th scope="row">{named(row.label)}</th>
                {columns.map((column, i) => (
                  <Fragment key={column}>
                    <td>{cell(row.values[i] ?? null, dollars)}</td>
                    {!i && compared && <td className="chg">{moved(row.label, row.values[0], row.values[1])}</td>}
                  </Fragment>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="note">
        {columns.length > 2 && <span className="swipe">Swipe the table for older {kind.per}s. </span>}
        {compared ? `The change is from the ${kind.per} before. ` : ''}Earnings per share are in {dollars ? 'dollars' : 'rupees'}. From Yahoo Finance.
      </p>
    </section>
  );
}
