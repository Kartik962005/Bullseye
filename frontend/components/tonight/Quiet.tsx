'use client';

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';

import { createPlot, type Plot } from '@/components/share/plot';
import { SEBI } from '@/components/site/Closing';
import { HeadSync } from '@/components/site/Header';
import { Num } from '@/components/site/Num';
import { DEFAULT_HUE, hueStyle, paintPage } from '@/lib/hues';
import type { Tonight } from '@/lib/tonight';
import { dayMonth, inr, pct, weekday } from '@/lib/ui';

/** The first screen on an evening without calls: the reason, over the Nifty. Mounted once per set of closes. */
export function Quiet({ title, children, closes }: { title: string; children: ReactNode; closes: Tonight['nifty'] }) {
  const [nifty] = useState(closes);
  const box = useRef<HTMLElement>(null);
  const plot = useRef<Plot | null>(null);
  const [at, setAt] = useState<number | null>(null);
  const drawn = Boolean(nifty && nifty.closes.length > 30);

  // The page may have been painted for a call that is over by now.
  useLayoutEffect(() => paintPage(DEFAULT_HUE), []);
  useEffect(() => {
    if (!drawn || !nifty) return;
    const root = box.current!;
    const one = <T extends Element = HTMLElement>(selector: string) => root.querySelector<T>(selector)!;
    const made = createPlot({ box: root, canvas: one<HTMLCanvasElement>('canvas'), head: one('.st'), scrub: one('.scrub'), bar: one('.bar') }, setAt);
    plot.current = made;
    made.show(nifty, nifty.closes.length);
    return () => {
      made.end();
      plot.current = null;
    };
  }, [drawn, nifty]);

  const last = nifty ? nifty.closes.length - 1 : 0;
  const i = at ?? last;
  return (
    <section className={`sh quiet${drawn ? '' : ' bare'}`} data-top="" ref={box} style={hueStyle(DEFAULT_HUE)}>
      <HeadSync />
      {drawn && <canvas aria-hidden="true" />}
      <div className="st">
        <div>
          <h1 className="lng">{title}</h1>
          {children}
        </div>
        {drawn && nifty && (
          <div className="spx">
            <Num value={inr(nifty.closes[i], 0)} quick={at !== null} />
            <p>Nifty 50, {i === last ? `${weekday(nifty.dates[i])}’s close` : `${weekday(nifty.dates[i])} ${dayMonth(nifty.dates[i])}`}</p>
            <p className="s2">{i === last ? `${pct((nifty.closes[last] / nifty.closes[0] - 1) * 100, 1)} in six months` : `${pct((nifty.closes[last] / nifty.closes[i] - 1) * 100, 1)} since then`}</p>
          </div>
        )}
      </div>
      {drawn && nifty && (
        <>
          <div
            className="scrub"
            tabIndex={0}
            role="slider"
            aria-label="Nifty 50 on each day. Use the left and right arrow keys."
            aria-valuemin={0}
            aria-valuemax={last}
            aria-valuenow={i}
            aria-valuetext={`${dayMonth(nifty.dates[i])}, ${inr(nifty.closes[i], 0)}`}
          />
          <div className="bar">
            <p className="sebi">{SEBI}</p>
          </div>
        </>
      )}
    </section>
  );
}
