'use client';

import useSWR from 'swr';

import { fetcher } from '@/lib/api';
import type { LiveRecord } from '@/lib/daily-picks';
import { dayMonth, weekday } from '@/lib/ui';

type Past = { target_date?: string | null; direction?: string | null; setup_type?: string | null; outcome: string; realized_r?: number | null };
type Row = { date: string; sell: boolean; text: string; made: number | null };

/** Past calls on this share and how each one ended. Nothing is shown for a share that was never called. */
export function ShareCalls({ symbol, name, record }: { symbol: string; name: string; record: LiveRecord | null }) {
  const { data } = useSWR<{ signals: Past[] }>(`/api/v1/stocks/${encodeURIComponent(symbol)}/track-record?limit=60`, fetcher, { revalidateOnFocus: false, errorRetryCount: 2 });

  // The same call sits in the list of every risk level; it counts once.
  const rows = new Map<string, Row>();
  for (const past of data?.signals ?? []) {
    if (past.setup_type !== 'forecast' || !past.target_date || !past.direction || !['WIN', 'LOSS'].includes(past.outcome)) continue;
    const key = `${past.target_date}:${past.direction}`;
    if (rows.has(key)) continue;
    const sell = past.direction === 'SELL';
    const edge = past.realized_r ?? null;
    rows.set(key, {
      date: past.target_date,
      sell,
      text: edge === null ? (past.outcome === 'WIN' ? 'right' : 'wrong') : `${edge >= 0 === sell ? 'trailed' : 'beat'} the market by ${Math.abs(edge).toFixed(1)}%`,
      made: null,
    });
  }
  // The last sessions also carry the plan's own result.
  for (const session of record?.sessions ?? []) {
    for (const call of session.calls) {
      const row = call.symbol === symbol ? rows.get(`${session.date}:${call.direction}`) : undefined;
      if (row && call.plan !== 'skipped' && typeof call.plan_pct === 'number') row.made = call.plan_pct;
    }
  }
  const list = [...rows.values()].sort((a, b) => b.date.localeCompare(a.date)).slice(0, 8);
  if (!list.length) return null;
  return (
    <section className="wrap rat">
      <h2>Recent calls on {name}</h2>
      <div className="rt">
        {list.map(row => (
          <div className="pc2" key={`${row.date}${row.sell}`}>
            <span>
              {weekday(row.date)} {dayMonth(row.date, true)}
              <small>{row.sell ? 'called to trail' : 'called to beat'}</small>
            </span>
            <span>{row.text}</span>
            <b className={row.made === null ? '' : row.made >= 0 ? 'up' : 'dn'}>{row.made === null ? '' : `${row.made >= 0 ? 'made' : 'lost'} ${Math.abs(row.made).toFixed(1)}%`}</b>
          </div>
        ))}
      </div>
      <p className="note">Each call is graded on the day it was for, from the open to the close, against the average of the 200 shares. The last column is the plan’s result after costs, kept for the last five sessions.</p>
    </section>
  );
}
