'use client';

import { Seen } from '@/components/site/Seen';
import { Spark } from '@/components/site/Spark';
import { Go } from '@/components/site/travel';
import type { SessionLevels } from '@/lib/daily-picks';
import { hueStyle } from '@/lib/hues';
import { liveState, type Live } from '@/lib/live';
import { sharePath } from '@/lib/market';
import { countWord, isSell, type Call } from '@/lib/tonight';
import { inr, weekday } from '@/lib/ui';
import { goalOf } from './hero-chart';

const percent = (fraction: number) => `${Math.abs(fraction * 100).toFixed(1)}%`;

/** How a call stands while the market is open, in one line. */
export function liveText(live: Live) {
  if (live.kind === 'skipped') return `It opened ${percent(live.gap)} lower at ${inr(live.open)}, so the plan leaves it alone.`;
  if (live.kind === 'stopped') return `It opened at ${inr(live.open)} and hit the stop. That is ${percent(live.result!)} lost, before costs.`;
  if (live.kind === 'target') return `It opened at ${inr(live.open)} and reached the target. That is ${percent(live.result!)} made, before costs.`;
  if (live.result === null || live.last === null) return `It opened at ${inr(live.open)}.`;
  return `It opened at ${inr(live.open)} and stands at ${inr(live.last)}: ${percent(live.result)} ${live.result >= 0 ? 'up' : 'down'} on the plan.`;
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
                  <b>{inr(call.stop)}</b>
                </span>
                <span>
                  {call.target ? 'Target' : sell ? 'Likely low' : 'Likely high'}
                  <b>{inr(goalOf(call))}</b>
                </span>
              </span>
              {live && <span className="now2">{liveText(live)}</span>}
            </Go>
          );
        })}
      </Seen>
    </>
  );
}
