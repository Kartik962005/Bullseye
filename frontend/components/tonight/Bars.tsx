'use client';

import { useMemo, useRef, useState, type CSSProperties, type PointerEvent } from 'react';

import { Seen, useSeen } from '@/components/site/Seen';
import type { LiveRecord, PlanStats } from '@/lib/daily-picks';
import { countWord, results, tallies } from '@/lib/tonight';
import { clamp, dayMonth, weekday } from '@/lib/ui';

const size = (v: number) => `${Math.abs(v).toFixed(1)}%`;

/** One bar for every call of the last sessions: up made money, down lost it. */
export function Bars({ record, names }: { record: LiveRecord; names: Record<string, string> }) {
  const calls = useMemo(() => results(record), [record]);
  const [on, setOn] = useState<number | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const plot = useRef<HTMLDivElement>(null);
  useSeen(box);
  if (!calls.length) return null;

  const hi = Math.max(0.2, ...calls.map(c => c.made));
  const lo = Math.min(-0.2, ...calls.map(c => c.made));
  const sessions = [...new Set(calls.map(c => c.date))];
  const won = calls.filter(c => c.made > 0).length;
  const picked = on === null ? null : calls[on];

  const nearest = (event: PointerEvent) => {
    if (event.type === 'pointermove' && event.pointerType !== 'mouse' && !event.pressure) return;
    let best = 0;
    let reach = Infinity;
    plot.current!.querySelectorAll<HTMLElement>('.gb > span').forEach((bar, i) => {
      const r = bar.getBoundingClientRect();
      const far = Math.abs(event.clientX - (r.left + r.width / 2));
      if (far < reach) [best, reach] = [i, far];
    });
    setOn(best);
  };

  return (
    <div className={`bars${on === null ? '' : ' some'}`} ref={box} style={{ '--z': `${(hi / (hi - lo)) * 100}%` } as CSSProperties}>
      <div
        className="bg"
        ref={plot}
        role="img"
        tabIndex={0}
        aria-label={`Every call of the last ${countWord(sessions.length)} sessions. ${won} of ${calls.length} made money. Use the left and right arrow keys to read them one by one.`}
        onPointerMove={nearest}
        onPointerDown={nearest}
        onPointerLeave={event => event.pointerType === 'mouse' && setOn(null)}
        onPointerCancel={() => setOn(null)}
        onBlur={() => setOn(null)}
        onKeyDown={event => {
          const by = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
          if (event.key === 'Escape') setOn(null);
          if (!by) return;
          event.preventDefault();
          setOn(now => clamp((now ?? (by > 0 ? -1 : calls.length)) + by, 0, calls.length - 1));
        }}
      >
        {sessions.map(date => {
          const own = calls.map((call, i) => ({ call, i })).filter(({ call }) => call.date === date);
          return (
            <div key={date} className={own.length < 5 ? 'gr few' : 'gr'} style={{ flexGrow: own.length }}>
              <div className="gb">
                {own.map(({ call, i }) => (
                  <span
                    key={i}
                    className={`${call.made >= 0 ? 'w' : 'l'}${on === i ? ' on' : ''}`}
                    style={{ '--v': `${Math.max(1.2, (Math.abs(call.made) / (hi - lo)) * 100).toFixed(2)}%`, '--i': i } as CSSProperties}
                  >
                    <i />
                  </span>
                ))}
              </div>
              <div className="gd">
                <s className="wd">{weekday(date).slice(0, 3)} </s>
                {dayMonth(date).split(' ')[0]}
                <s> {dayMonth(date).split(' ')[1]}</s>
              </div>
            </div>
          );
        })}
      </div>
      <p className="bt" aria-live="polite">
        {picked ? (
          <>
            <b>{names[picked.symbol] ?? picked.symbol}</b> {picked.move === null ? 'was called' : `${picked.move < 0 ? 'fell' : 'rose'} ${size(picked.move)}`} on {dayMonth(picked.date)} and the call {picked.made >= 0 ? 'made' : 'lost'} {size(picked.made)}
          </>
        ) : (
          `Each bar is one call from the last ${countWord(sessions.length)} sessions. Up made money, down lost it.`
        )}
      </p>
    </div>
  );
}

/** How often calls made money: lately, since the start, and on older data. */
export function Tallies({ record, tested }: { record: LiveRecord | null; tested: PlanStats | null }) {
  const rows = tallies(record, tested);
  if (!rows.length) return null;
  return (
    <Seen as="ul" className="sets" aria-label="How often a call made money">
      {rows.map(row => {
        const share = Math.round((row.wins / row.of) * 100);
        return (
          <li key={row.name}>
            <span>{row.name}</span>
            <b>
              {row.wins.toLocaleString('en-IN')} of {row.of.toLocaleString('en-IN')}
            </b>
            <span className="tr" style={{ '--w': `${share}%` } as CSSProperties}>
              <i />
            </span>
            <b className="pc">{share}%</b>
          </li>
        );
      })}
    </Seen>
  );
}
