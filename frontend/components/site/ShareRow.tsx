import type { ReactNode } from 'react';

import { hueStyle, type HueName } from '@/lib/hues';
import { inr, pct } from '@/lib/ui';

/** A share's name and, in small, its symbol, unless they are the same word. */
export const Named = ({ name, sym }: { name: string; sym: string }) => (
  <>
    {name}
    {name !== sym && <small>{sym}</small>}
  </>
);

/** What stands in a row of a list: the sector's colour, the name, the price and the day's move. */
export function ShareLine({ name, sym, hue, price, change, extra, currency = '' }: { name: string; sym: string; hue: HueName; price: number | null; change: number | null; extra?: ReactNode; currency?: string }) {
  return (
    <>
      <span className="pt" style={hueStyle(hue)} />
      <span className="nm">
        <Named name={name} sym={sym} />
      </span>
      {extra}
      <span className="pr">{price === null ? '' : `${currency}${inr(price)}`}</span>
      <span className={`dy ${change === null || Number(change.toFixed(2)) === 0 ? '' : change > 0 ? 'up' : 'dn'}`}>{change === null ? '' : pct(change)}</span>
    </>
  );
}
