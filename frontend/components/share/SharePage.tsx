'use client';

import { Closing } from '@/components/site/Closing';
import { ShareLine } from '@/components/site/ShareRow';
import { Go } from '@/components/site/travel';
import { sharePath } from '@/lib/market';
import type { SharePage as Facts } from '@/lib/share-page';
import { passedOver, type PassedOver, type Tonight } from '@/lib/tonight';
import { useClock, useTonight } from '@/lib/tonight-client';
import { longDay, weekday, whenIs } from '@/lib/ui';
import { ShareCalls } from './ShareCalls';
import { ShareCheck } from './ShareCheck';
import { ShareNumbers } from './ShareNumbers';
import { SharePlan } from './SharePlan';
import { ShareStatements } from './ShareStatements';
import { ShareStudies } from './ShareStudies';
import { ShareTop } from './ShareTop';

/** One share: its line, tonight's plan if it was called, its numbers and its accounts. */
export function SharePage({ share, first, passed }: { share: Facts; first?: Tonight; passed?: PassedOver }) {
  const { tonight } = useTonight(first);
  const clock = useClock();
  const { symbol, name, ticker, group, moves, near } = share;
  // A list whose session is over is history, not tonight's calls.
  const ahead = (target: string) => !(clock && target < clock.sessionDate);
  const list = tonight?.target && ahead(tonight.target) ? tonight : null;
  const call = share.currency === '₹' ? list?.calls.find(c => c.symbol === symbol) : undefined;
  // The server's page already says so; the browser's own answer then takes over.
  const over = share.currency !== '₹' || call ? undefined : tonight ? list && passedOver(list) : passed && ahead(passed.target) ? passed : undefined;

  return (
    <main id="main" tabIndex={-1}>
      <ShareTop key={ticker} share={share} />
      {call && list ? (
        <SharePlan key={list.id} call={call} tonight={list} target={list.target!} />
      ) : (
        over && <NotCalled name={name} list={over} today={clock?.today ?? over.today} />
      )}
      {group && (
        <section className="wrap rat">
          <h2>
            Against {group.size.toLocaleString('en-IN')} {group.name} shares
          </h2>
          <ShareNumbers rows={group.rows} name={name} />
        </section>
      )}
      {moves && moves.rows.length > 0 && (
        <section className="wrap rat">
          <h2>How it has moved</h2>
          <ShareNumbers rows={moves.rows} name={name} />
          <p className="note">
            Compared with all {moves.size.toLocaleString('en-IN')} shares.
            {share.asOf ? ` These numbers are from ${longDay(share.asOf)}.` : ''}
            {share.worth ? ` The company is worth about ${share.worth}.` : ''}
          </p>
        </section>
      )}
      <ShareStudies ticker={ticker} />
      {share.currency === '₹' && <ShareCalls symbol={symbol} name={name} record={tonight?.record ?? null} />}
      <ShareStatements ticker={ticker} dollars={share.currency === '$'} />
      <ShareCheck ticker={ticker} currency={share.currency} />
      {near && (
        <section className="wrap near">
          <h2>{near.title}</h2>
          <div className="rows">
            {near.shares.map(s => (
              <Go key={s.sym} className="hit" href={sharePath(s.sym)}>
                <ShareLine {...s} />
              </Go>
            ))}
          </div>
        </section>
      )}
      {!near && <div className="gap" />}
      <Closing />
    </main>
  );
}

function NotCalled({ name, list, today }: { name: string; list: PassedOver; today: string }) {
  return (
    <section className="wrap tomorrow">
      <div className="two">
        <h2>
          No call on {name} for {weekday(list.target)}
        </h2>
        <div>
          <p>
            Every evening Bullseye reads 200 large shares and calls only the few most likely to {list.sells ? 'trail' : 'move against'} the market {whenIs(list.target, today)}. The rest of this page is here for every share.
          </p>
          <Go className="lk" href="/">
            See the {list.calls === 1 ? 'one call' : 'calls'} it made
          </Go>
        </div>
      </div>
    </section>
  );
}
