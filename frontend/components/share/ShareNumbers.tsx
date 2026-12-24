import type { CSSProperties } from 'react';

import { Seen } from '@/components/site/Seen';
import type { Compared } from '@/lib/share-page';

/** A share's numbers, each on a line from the lowest of its group to the highest. */
export function ShareNumbers({ rows, name }: { rows: Compared[]; name: string }) {
  return (
    <Seen as="ul" className="rt">
      <li className="rh" aria-hidden="true">
        <span />
        <b>{name}</b>
        <span className="rk0">Low to high in the group</span>
        <span className="rm">Middle one</span>
      </li>
      {rows.map(row => (
        <li key={row.key}>
          <span>{row.name}</span>
          <b>{row.value}</b>
          <span className="rk">{row.rank !== null && <i style={{ '--x': (row.rank * 100).toFixed(1) } as CSSProperties} />}</span>
          <span className="rm">{row.middle ?? ''}</span>
        </li>
      ))}
    </Seen>
  );
}
