'use client';

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import useSWR from 'swr';

import { SEBI } from '@/components/site/Closing';
import { Num } from '@/components/site/Num';
import { Go } from '@/components/site/travel';
import { fetcher } from '@/lib/api';
import { hueStyle, paintPage } from '@/lib/hues';
import type { SharePage } from '@/lib/share-page';
import type { DayBar } from '@/lib/studies';
import { useClock } from '@/lib/tonight-client';
import { dayMonth, longDay, pct, priceText, weekday } from '@/lib/ui';
import { dayOf, useBars } from './bars';
import { createPlot, indiaTime, type Plot, type Series } from './plot';

const PERIODS = [
  { id: '1d', name: '1 day', short: '1D', range: '1d', n: Infinity, said: '' },
  { id: '1m', name: '1 month', short: '1M', range: '1y', n: 22, said: 'in a month' },
  { id: '3m', name: '3 months', short: '3M', range: '1y', n: 63, said: 'in three months' },
  { id: '6m', name: '6 months', short: '6M', range: '1y', n: 120, said: 'in six months' },
  { id: '1y', name: '1 year', short: '1Y', range: '1y', n: 250, said: 'in a year' },
  { id: 'all', name: 'All years', short: 'All', range: 'max', n: Infinity, said: '' },
] as const;
type Period = (typeof PERIODS)[number];

function seriesOf(bars: DayBar[] | undefined, minutes: boolean, last: { price: number; day: string } | null): Series | null {
  const kept = (Array.isArray(bars) ? bars : []).filter((bar): bar is DayBar & { close: number } => typeof bar.close === 'number' && bar.close > 0);
  if (kept.length < 2) return null;
  const closes = kept.map(bar => bar.close);
  const dates = kept.map(bar => (minutes ? bar.date : dayOf(bar.date)));
  if (last && !minutes) {
    // The line ends at the price of this moment, not at the last stored close.
    const end = dates[dates.length - 1];
    if (last.day > end) {
      dates.push(last.day);
      closes.push(last.price);
    } else if (last.day === end) closes[closes.length - 1] = last.price;
  }
  return { closes, dates, minutes };
}

/** True once something has been waited for so long that the wait needs a word. */
function useSlow(waiting: boolean, ms = 5000) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!waiting) return;
    const timer = window.setTimeout(() => setSlow(true), ms);
    return () => window.clearTimeout(timer);
  }, [waiting, ms]);
  return waiting && slow;
}

/** The first screen of a share: its name, its price, and its line. */
export function ShareTop({ share }: { share: SharePage }) {
  const { ticker, name, symbol, currency } = share;
  const [period, setPeriod] = useState<Period>(PERIODS[2]);
  const [at, setAt] = useState<number | null>(null);
  const clock = useClock();
  const daily = useBars(ticker, '1y');
  const other = useBars(ticker, period.range === '1y' ? null : period.range);
  const { data: quote } = useSWR<{ price: number | null; change_percent: number | null; day?: string | null }>(`/api/v1/quote/${encodeURIComponent(ticker)}`, fetcher, {
    refreshInterval: 45_000,
    errorRetryCount: 2,
  });

  const live = typeof quote?.price === 'number' && quote.price > 0 ? quote.price : null;
  const lastBar = daily.data?.length ? dayOf(daily.data[daily.data.length - 1].date) : null;
  // The day the price is from. Without it: during a session the newest daily bar can be a few minutes behind the clock.
  const day = (live !== null && quote?.day) || (lastBar && clock?.phase === 'open' && currency === '₹' && clock.today > lastBar ? clock.today : lastBar);
  const end = useMemo(() => (live !== null && day ? { price: live, day } : null), [live, day]);

  const minutes = period.range === '1d';
  const bars = period.range === '1y' ? daily.data : other.data;
  const series = useMemo(() => seriesOf(bars, minutes, end), [bars, minutes, end]);
  const count = series ? Math.min(period.n, series.closes.length) : 0;

  // The plot keeps the last series while the next one is on its way.
  const box = useRef<HTMLElement>(null);
  const plot = useRef<Plot | null>(null);
  const [drawn, setDrawn] = useState<{ series: Series; period: Period; count: number } | null>(null);
  if (series && (drawn?.series !== series || drawn.period !== period)) setDrawn({ series, period, count });

  useLayoutEffect(() => paintPage(share.hue), [share.hue]);
  useEffect(() => {
    const root = box.current!;
    const one = <T extends Element = HTMLElement>(selector: string) => root.querySelector<T>(selector)!;
    plot.current = createPlot({ box: root, canvas: one<HTMLCanvasElement>('canvas'), head: one('.st'), scrub: one('.scrub'), bar: one('.bar') }, setAt);
    return () => {
      plot.current?.end();
      plot.current = null;
    };
  }, [ticker]);
  useEffect(() => {
    if (drawn) plot.current?.show(drawn.series, drawn.count);
  }, [drawn]);

  const dailyCloses = daily.data?.filter(bar => bar.close) ?? [];
  const before = dailyCloses.length > 1 ? dailyCloses[dailyCloses.length - 2].close : null;
  const price = live ?? drawn?.series.closes.at(-1) ?? share.price;
  const change = quote?.change_percent ?? (price && before && lastBar === day ? (price / before - 1) * 100 : share.change);
  // The live move can arrive before the history that says which day it belongs to.
  const from = day ?? (typeof quote?.change_percent === 'number' ? null : share.asOf);
  const said = !from ? '' : clock && from === clock.today ? 'today' : `on ${clock && Date.parse(clock.today) - Date.parse(from) < 6 * 86400000 ? weekday(from) : longDay(from)}`;

  const shown = drawn?.series;
  const last = shown ? shown.closes.length - 1 : 0;
  const index = shown && at !== null && at <= last ? at : null;
  const start = shown ? shown.closes[Math.max(0, last + 1 - drawn!.count)] : null;
  let one = change === null || change === undefined ? '' : `${Number(change.toFixed(2)) === 0 ? 'No change' : pct(change)} ${said}`;
  let two = '';
  if (shown && index !== null) {
    one = shown.minutes ? indiaTime(shown.dates[index]) : `${weekday(shown.dates[index])} ${longDay(shown.dates[index])}${drawn!.period.id === 'all' ? ` ${shown.dates[index].slice(0, 4)}` : ''}`;
    two = index === last ? 'The latest price' : `${pct((shown.closes[last] / shown.closes[index] - 1) * 100, 1)} since then`;
  } else if (shown && start) {
    const gain = pct((shown.closes[last] / start - 1) * 100, 1);
    two = shown.minutes ? `${gain} since the open` : drawn!.period.said ? `${gain} ${drawn!.period.said}` : `${gain} since ${dayMonth(shown.dates[0], true).replace(/^\d+ /, '')}`;
  }
  const failed = !drawn && Boolean(period.range === '1y' ? daily.error : other.error);
  const empty = !drawn && Boolean(bars) && !series;
  const waiting = !drawn && !failed && !empty;
  const slow = useSlow(waiting);

  return (
    <section className="sh" data-top="" ref={box} style={hueStyle(share.hue)}>
      <canvas aria-hidden="true" />
      <div className="st">
        <div>
          <h1 className={name.length > 24 ? 'lng' : undefined}>{name}</h1>
          <p>{[symbol === name ? '' : symbol, share.exchange === 'NSE' ? '' : share.exchange, share.sector].filter(Boolean).join(', ')}</p>
          <Go className="lk" href={`/ask-ai?ticker=${encodeURIComponent(ticker)}&symbol=${encodeURIComponent(symbol)}`}>
            Ask about it
          </Go>
        </div>
        <div className="spx">
          <Num value={price === null || price === undefined ? '…' : priceText(index !== null && shown ? shown.closes[index] : price, currency)} quick={index !== null} />
          <p>{one || '\u00a0'}</p>
          <p className="s2">{two || '\u00a0'}</p>
        </div>
      </div>
      {waiting && (
        <p className="soon" aria-live="polite">
          <i />
          {slow && <span>Fetching the prices. This can take up to a minute.</span>}
        </p>
      )}
      {!drawn && (failed || empty) && (
        <p className="nochart">
          {empty ? 'There is no price history for this share.' : 'The chart did not load.'}{' '}
          {failed && (
            <button type="button" className="lk" onClick={() => void (period.range === '1y' ? daily.mutate() : other.mutate())}>
              Try again
            </button>
          )}
        </p>
      )}
      <div
        className="scrub"
        tabIndex={drawn ? 0 : -1}
        role="slider"
        aria-label="Price over time. Use the left and right arrow keys."
        aria-valuemin={0}
        aria-valuemax={last}
        aria-valuenow={index ?? last}
        aria-valuetext={shown ? `${one}, ${priceText(shown.closes[index ?? last], currency)}` : 'Loading'}
      />
      <div className="bar">
        <div className="who per" role="radiogroup" aria-label="Period">
          {PERIODS.map((p, i) => (
            <button
              key={p.id}
              type="button"
              role="radio"
              aria-checked={p === period}
              aria-label={p.name}
              tabIndex={p === period ? 0 : -1}
              onClick={() => setPeriod(p)}
              onKeyDown={event => {
                const by = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
                if (!by) return;
                event.preventDefault();
                const next = PERIODS[i + by];
                if (!next) return;
                setPeriod(next);
                (event.currentTarget.parentElement!.children[i + by] as HTMLElement).focus();
              }}
            >
              <span className="wide">{p.name}</span>
              <span className="thin">{p.short}</span>
              <i />
            </button>
          ))}
        </div>
        <p className="sebi">{SEBI}</p>
      </div>
    </section>
  );
}
