'use client';

import { useMemo } from 'react';
import useSWRImmutable from 'swr/immutable';

import { runScreenSql } from '@/app/screens/screen-data';
import { rowOfScreen, type TableRow } from '@/lib/columns';
import { inr, longDay } from '@/lib/ui';
import { SharesTable } from './SharesTable';

/** The table of one ready-made list. The server hands it over; if it could not, the browser asks. */
export function ScreenTable({ slug, sql, columns, rows: given, asOf }: { slug: string; sql: string; columns: string[]; rows: TableRow[] | null; asOf: string | null }) {
  const { data, error, mutate } = useSWRImmutable(given ? null : ['screen', slug], () => runScreenSql(sql));
  const asked = useMemo(() => data?.rows?.map(rowOfScreen), [data]);
  const rows = given ?? asked;
  const day = asOf ?? data?.as_of;
  return (
    <section className="wrap list">
      {rows ? (
        <SharesTable
          title={rows.length ? `${inr(rows.length, 0)} ${rows.length === 1 ? 'share passes' : 'shares pass'}` : 'Nothing passes tonight'}
          rows={rows}
          columns={columns}
          empty={<p>No share meets every rule right now. The list is made again after each session.</p>}
          file={`bullseye-${slug}`}
        />
      ) : error ? (
        <div className="none">
          <p>The list did not load. The server may be waking up.</p>
          <button type="button" className="lk" onClick={() => void mutate()}>
            Try again
          </button>
        </div>
      ) : (
        <p className="none">Loading the list.</p>
      )}
      {day && <p className="note">Prices and ratios are from the close of {longDay(day)}.</p>}
    </section>
  );
}
