import 'server-only';

import { unstable_cache } from 'next/cache';

import { getScreenBySlug, type RunResult } from '@/app/screens/screen-data';
import { rowOfScreen, type TableRow } from '@/lib/columns';
import { fromBackend } from './backend';

/** The shares that pass a ready-made list tonight. Kept for an hour; the table behind it changes once a night. */
export const getScreenRows = unstable_cache(
  async (slug: string): Promise<{ rows: TableRow[]; asOf: string | null }> => {
    const screen = getScreenBySlug(slug)!;
    const answer = await fromBackend<RunResult>(
      '/api/v1/screener/run',
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ sql: screen.sql }), cache: 'no-store' },
      40000,
    );
    if (answer.error || !answer.rows) throw new Error(answer.error ?? 'The screener gave no rows');
    return {
      // Only the numbers this list shows travel to the browser.
      rows: answer.rows.map(rowOfScreen).map(row => ({ ...row, n: Object.fromEntries(screen.columns.map(id => [id, row.n[id] ?? null])) })),
      asOf: answer.as_of ?? null,
    };
  },
  ['screen-rows-1'],
  { revalidate: 3600, tags: ['market'] },
);
