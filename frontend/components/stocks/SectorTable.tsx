'use client';

import { useMemo, useState } from 'react';

import type { TableRow } from '@/lib/columns';
import { inr } from '@/lib/ui';
import { SharesTable } from './SharesTable';

const SIZES = [
  { id: 'all', name: 'All sizes', fits: () => true },
  { id: 'large', name: 'Large, over ₹1 lakh crore', fits: (v: number) => v >= 100000 },
  { id: 'mid', name: 'Mid, from ₹30,000 crore', fits: (v: number) => v >= 30000 && v < 100000 },
  { id: 'small', name: 'Small, under ₹30,000 crore', fits: (v: number) => v < 30000 },
];
const COLUMNS = ['price', 'change', 'ret1m', 'ret1y', 'pe', 'roe', 'dy', 'mcap'];

export function SectorTable({ rows, file }: { rows: TableRow[]; file: string }) {
  const [size, setSize] = useState('all');
  const shown = useMemo(() => {
    const picked = SIZES.find(s => s.id === size)!;
    return size === 'all' ? rows : rows.filter(row => typeof row.n.mcap === 'number' && picked.fits(row.n.mcap));
  }, [rows, size]);
  return (
    <SharesTable
      key={size}
      title={`${inr(shown.length, 0)} ${shown.length === 1 ? 'share' : 'shares'}`}
      tools={
        <label className="sel">
          <span>Size</span>
          <select value={size} onChange={event => setSize(event.target.value)}>
            {SIZES.map(s => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
      }
      rows={shown}
      columns={COLUMNS}
      start={{ key: 'mcap', dir: -1 }}
      empty={<p>No share of this size is in the sector.</p>}
      file={file}
    />
  );
}
