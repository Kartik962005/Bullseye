'use client';

import type { SumTable } from '@/app/screens/screen-data';
import { Grid } from '@/components/site/Grid';
import { Go } from '@/components/site/travel';
import { sumColumn } from '@/lib/columns';

/** What a query worked out for groups of shares: the average P/E of each sector, or how many fit. */
export function SumGrid({ table: { columns, rows } }: { table: SumTable }) {
  const said = columns.map(sumColumn);
  const sector = columns[0] === 'sector';
  return (
    <Grid name="The numbers" head={said.map(column => column.name)}>
      {rows.map(([first, ...rest], r) => (
        <tr key={r}>
          <th scope="row">{sector && first ? <Go href={`/screens/sector/${encodeURIComponent(first)}`}>{said[0].print(first)}</Go> : said[0].print(first)}</th>
          {rest.map((value, c) => (
            <td key={c} className={!said[c + 1].signed || typeof value !== 'number' || !Number(value.toFixed(2)) ? undefined : value > 0 ? 'up' : 'dn'}>
              {said[c + 1].print(value)}
            </td>
          ))}
        </tr>
      ))}
    </Grid>
  );
}
