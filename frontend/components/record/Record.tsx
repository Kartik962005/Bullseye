'use client';

import type { CSSProperties } from 'react';

import { Closing } from '@/components/site/Closing';
import { Go } from '@/components/site/travel';
import { Bars, Tallies } from '@/components/tonight/Bars';
import type { GradedCall, LiveRecord, PlanStats, ScoredSession } from '@/lib/daily-picks';
import { sharePath } from '@/lib/market';
import { countWord, sinceText, type Tonight } from '@/lib/tonight';
import { useTonight } from '@/lib/tonight-client';
import { inr, longDay, weekday } from '@/lib/ui';

const size = (v: number, digits = 2) => `${Math.abs(v).toFixed(digits)}%`;

/** The first session a model made the calls for, where the record also holds calls of the one before it. */
const FIRST_SESSION: Record<string, string> = { 'forecast-v4-h1': '2026-12-28', 'forecast-v4.1-h1': '2026-12-28' };

/** The record: every call of the last sessions and the totals behind it, good or bad. */
export function Record({ first }: { first: Tonight }) {
  const { tonight, failed } = useTonight(first);
  const { record, tested, names, model } = tonight ?? first;
  const sessions = record?.sessions ?? [];
  // Every bar fits its row: the line between lost and made stands where the biggest loss and the biggest gain leave it.
  const all = sessions.flatMap(session => session.calls.map(call => madeBy(call) ?? 0));
  const lost = Math.max(0, ...all.map(v => -v));
  const span = lost + Math.max(0, ...all) || 1;
  return (
    <main id="main" tabIndex={-1}>
      <section className="wrap rd">
        <div className="two">
          <h1>The record</h1>
          <Totals record={record} failed={failed} />
        </div>
        {record && <Bars record={record} names={names} />}
        <Tallies record={record} tested={tested} />
        <Counted tested={tested} since={(model && FIRST_SESSION[model]) || null} />
      </section>
      {sessions.length > 0 && (
        <section className="wrap sessions" style={{ '--zero': `${((lost / span) * 100).toFixed(1)}%` } as CSSProperties}>
          {sessions.map(session => (
            <Session key={session.date} session={session} names={names} span={span} />
          ))}
        </section>
      )}
      <Closing />
    </main>
  );
}

function Totals({ record, failed }: { record: LiveRecord | null; failed: boolean }) {
  const plan = record?.plan;
  if (!plan?.taken) return <p>{failed ? 'The record did not load. We try again every few seconds.' : 'No call has been graded yet.'}</p>;
  const gain = plan.avg_pct ?? 0;
  return (
    <p>
      Since {sinceText(record!.since)}, {inr(plan.taken, 0)} calls could be traded as planned. {inr(plan.wins, 0)} of them made money. After costs, a call {gain >= 0 ? 'made' : 'lost'} {size(gain)} on
      average{gain < 0 ? ', and we show it either way.' : gain < 0.15 ? ', so the gain is thin so far.' : '.'}
    </p>
  );
}

/** How a call is counted, and what the older test found, bad runs included. */
function Counted({ tested, since }: { tested: PlanStats | null; since: string | null }) {
  const cost = tested ? size(tested.cost * 100) : '0.15%';
  const halves = Boolean(tested?.target_share && tested.target_share < 1);
  return (
    <p className="note">
      Calls are fixed before the market opens and never changed after. A sell counts from the 9:15 open to its stop, its target or the close, less {cost} for costs. It is left out if the share opens below the lowest price we named.
      {halves && ' Since 1 January 2027 the target takes half of the shares and the rest goes on to the stop or the close; before that it took them all, and stood further away.'}
      {tested && (
        <>
          {' '}
          The older test ran the same rules on past prices, and a call {tested.avg_after_cost >= 0 ? 'made' : 'lost'} {size(tested.avg_after_cost * 100)} there after costs.
          {tested.losing_streak && tested.max_drawdown ? ` Its worst run was ${countWord(tested.losing_streak)} losing days, and the account once fell ${size(tested.max_drawdown * 100, 0)} from its peak.` : ''}
          {since && ` That test is of our newer model, which makes the calls from ${longDay(since)} on.`}
        </>
      )}{' '}
      The tick marks half.
    </p>
  );
}

function verdict(session: ScoredSession) {
  const { calls } = session;
  const sells = calls.every(call => call.direction === 'SELL');
  const went = session.moved ?? calls.filter(call => call.moved).length;
  const fell = sells ? `${went} of ${calls.length} fell.` : `${went} of ${calls.length} went the right way.`;
  const average = session.plan_avg_pct;
  return typeof average === 'number' ? `${fell} A call ${average >= 0 ? 'made' : 'lost'} ${size(average)} on average.` : fell;
}

const ENDED: Partial<{ [plan in NonNullable<GradedCall['plan']>]: string }> = { stopped: 'stopped', target: 'target hit' };
const endOf = (call: GradedCall) => (call.plan ? `${ENDED[call.plan] ?? ''}${call.plan_rest === 'stopped' ? ', then stopped' : ''}` : '');

/** What a call made as planned, or null if it could not be traded. */
const madeBy = (call: GradedCall) => (call.plan !== 'skipped' && typeof call.plan_pct === 'number' ? call.plan_pct : null);

function Session({ session, names, span }: { session: ScoredSession; names: Record<string, string>; span: number }) {
  const calls = [...session.calls].sort((a, b) => (b.plan_pct ?? -Infinity) - (a.plan_pct ?? -Infinity));
  return (
    <div className="ses">
      <div>
        <h2>
          {weekday(session.date)} {longDay(session.date)}
        </h2>
        <p>{verdict(session)}</p>
      </div>
      <div>
        {calls.map(call => {
          const made = madeBy(call);
          const move = call.move_pct;
          return (
            <Go key={`${call.symbol}${call.direction}`} className="rw" href={sharePath(call.symbol)}>
              <span className="nm">{names[call.symbol] ?? call.symbol}</span>
              <span className="mv">
                {typeof move === 'number' ? `${move < 0 ? 'fell' : 'rose'} ${size(move, 1)}` : ''}
                {endOf(call) && <i>{endOf(call)}</i>}
              </span>
              <span className="bl">{made !== null && <i className={made >= 0 ? 'w' : 'l'} style={{ '--v': `${((Math.abs(made) / span) * 100).toFixed(1)}%` } as CSSProperties} />}</span>
              {made === null ? <span className="sk">not traded</span> : <b className={made >= 0 ? 'up' : 'dn'}>{`${made >= 0 ? 'made' : 'lost'} ${size(made, 1)}`}</b>}
            </Go>
          );
        })}
      </div>
    </div>
  );
}
