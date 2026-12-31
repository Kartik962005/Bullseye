'use client';

import { Seen } from '@/components/site/Seen';
import { Spark } from '@/components/site/Spark';
import { Go } from '@/components/site/travel';
import type { SessionLevels } from '@/lib/daily-picks';
import { hueStyle } from '@/lib/hues';
import { liveState, type Live } from '@/lib/live';
import { sharePath } from '@/lib/market';
import { countWord, goalName, inHalves, isSell, type Call } from '@/lib/tonight';
import { inr, weekday } from '@/lib/ui';
import { goalOf } from './hero-chart';

const percent = (fraction: number) => `${Math.abs(fraction * 100).toFixed(1)}%`;

/** How a call stands while the market is open: the stop and the target for its real opening price, and the trade so far. */
export function liveText(live: Live, call: Call) {
  const opened = `It opened at ${inr(live.open)}`;
  if (live.kind === 'skipped') return `It opened ${percent(live.gap)} lower at ${inr(live.open)}, so it is left out today.`;
  if (live.kind === 'both') return `${opened} and has touched both the stop and the target. This evening’s record works out which came first.`;
  if (live.kind === 'stopped') return `${opened} and hit the stop at ${inr(live.stop)}. That is ${percent(live.result!)} lost, before costs.`;
  const so = live.result === null ? '' : `${percent(live.result)} ${live.result >= 0 ? 'up' : 'down'}, before costs`;
  if (live.kind === 'target') {
    return inHalves(call)
      ? `${opened} and reached the target at ${inr(live.target!)}, so half is bought back.${so && ` With the rest at ${inr(live.last!)}, the trade is ${so}.`}`
      : `${opened} and reached the target. That is ${percent(live.result!)} made, before costs.`;
  }
  return `${opened}, so the stop is ${inr(live.stop)}${live.target ? ` and the target ${inr(live.target)}` : ''}.${so && ` At ${inr(live.last!)} the trade is ${so}.`}`;
}

export function Trio({ calls, target, levels }: { calls: Call[]; target: string; levels: SessionLevels | undefined }) {
  const n = calls.length;
  const all = n === 1 ? 'The call' : n === 2 ? 'Both' : `All ${countWord(n)}`;
  return (
    <>
      <section className="wrap three-h">
        <h2>
          {all} for {weekday(target)}
        </h2>
        <p>Press one for its chart, its numbers and its plan.</p>
      </section>
      <Seen className="trio" style={{ '--cols': n < 4 ? n : n === 4 ? 2 : 3 } as React.CSSProperties}>
        {calls.map(call => {
          const sell = isSell(call);
          const live = levels ? liveState(levels.levels[call.symbol], call) : null;
          // Once the share has opened, its stop and target are those for the real opening price.
          const opened = live && live.kind !== 'skipped' ? live : null;
          return (
            <Go key={call.symbol} className="tri" href={sharePath(call.symbol)} style={hueStyle(call.hue)}>
              <span className="tn">
                {call.name}
                <small>{call.sector}</small>
              </span>
              <Spark closes={call.closes.slice(-120)} width={480} height={190} />
              <span className="tp">
                <b>{Math.round(call.chance)}%</b>
                <small>chance it {sell ? 'trails' : 'beats'} the market</small>
              </span>
              <span className="tx">
                <span>
                  {sell ? 'Sell at' : 'Buy at'}
                  <b>{call.sellAt ? inr(call.sellAt) : 'the open'}</b>
                </span>
                <span>
                  Stop
                  <b>{inr(opened?.stop ?? call.stop)}</b>
                </span>
                <span>
                  {goalName(call)}
                  <b>{inr(opened?.target ?? goalOf(call))}</b>
                </span>
              </span>
              {live && <span className="now2">{liveText(live, call)}</span>}
            </Go>
          );
        })}
      </Seen>
    </>
  );
}
